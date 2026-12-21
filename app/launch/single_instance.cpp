#include "single_instance.hpp"

#include <QCryptographicHash>
#include <QDeadlineTimer>
#include <QDir>
#include <QFile>
#include <QLocalSocket>
#include <QLockFile>
#include <QThread>

#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include <cerrno>

namespace sumshade::launch {
namespace {

constexpr auto request = "activate\n";
constexpr auto reply = "ok\n";
// sockaddr_un::sun_path holds 108 bytes including the terminator; stay below it.
constexpr qsizetype maxSocketPath = 100;

QString displayKey()
{
    const auto wayland = qEnvironmentVariable("WAYLAND_DISPLAY");
    if (!wayland.isEmpty()) {
        return QStringLiteral("wayland:") + wayland;
    }
    auto x11 = qEnvironmentVariable("DISPLAY");
    if (!x11.isEmpty()) {
        // ":0" and ":0.0" name the same X server; drop the screen number.
        const auto colon = x11.lastIndexOf(u':');
        const auto dot = x11.indexOf(u'.', colon + 1);
        if (colon >= 0 && dot > colon) {
            x11.truncate(dot);
        }
        return QStringLiteral("x11:") + x11;
    }
    return QStringLiteral("none");
}

bool ownedPrivateDirectory(const QByteArray& path, bool requirePrivateMode)
{
    struct stat info {};
    if (::lstat(path.constData(), &info) != 0 || !S_ISDIR(info.st_mode) ||
        info.st_uid != ::geteuid()) {
        return false;
    }
    return !requirePrivateMode || (info.st_mode & 077) == 0;
}

// A directory only this user can use, or empty.
QString privateDirectory(const QString& base, bool shared)
{
    if (base.isEmpty() || !QDir::isAbsolutePath(base)) {
        return {};
    }
    if (!shared) {
        // XDG_RUNTIME_DIR is already per-user (and normally mode 0700).
        return ownedPrivateDirectory(QFile::encodeName(base), false) ? QDir::cleanPath(base)
                                                                      : QString{};
    }
    const auto dir = QDir::cleanPath(base) + QStringLiteral("/sumshade-%1").arg(::geteuid());
    const auto encoded = QFile::encodeName(dir);
    if (::mkdir(encoded.constData(), 0700) != 0 && errno != EEXIST) {
        return {};
    }
    return ownedPrivateDirectory(encoded, true) ? dir : QString{};
}

QString chooseSocketPath()
{
    const auto runtimeDir = qEnvironmentVariable("XDG_RUNTIME_DIR");
    const auto key = QStringLiteral("sumshade\n%1\n%2\n%3")
                         .arg(::geteuid())
                         .arg(QDir::cleanPath(runtimeDir), displayKey())
                         .toUtf8();
    const auto hash = QString::fromLatin1(
        QCryptographicHash::hash(key, QCryptographicHash::Sha256).toHex().left(24));
    const auto name = QStringLiteral("/sumshade-%1.sock").arg(hash);

    // A long runtime directory (e.g. in a deep test checkout) cannot hold a
    // Unix socket. The hash still includes it, so the scope is unchanged.
    const struct {
        QString base;
        bool shared;
    } candidates[] = {
        {runtimeDir, false}, {QDir::tempPath(), true}, {QStringLiteral("/tmp"), true}};
    for (const auto& candidate : candidates) {
        const auto dir = privateDirectory(candidate.base, candidate.shared);
        if (!dir.isEmpty() && QFile::encodeName(dir + name).size() <= maxSocketPath) {
            return dir + name;
        }
    }
    return {};
}

bool sameUser(const QLocalSocket& socket)
{
    struct ucred peer {};
    socklen_t size = sizeof(peer);
    return ::getsockopt(static_cast<int>(socket.socketDescriptor()), SOL_SOCKET, SO_PEERCRED, &peer,
                        &size) == 0 &&
           peer.uid == ::geteuid();
}

// One request/acknowledgement exchange with a running instance.
bool requestActivation(const QString& path, QDeadlineTimer deadline)
{
    QLocalSocket socket;
    socket.connectToServer(path);
    if (!socket.waitForConnected(std::min<qint64>(500, deadline.remainingTime())) ||
        !sameUser(socket)) {
        return false;
    }
    socket.write(request);
    if (!socket.waitForBytesWritten(std::min<qint64>(1000, deadline.remainingTime()))) {
        return false;
    }
    QByteArray answer;
    while (!answer.contains('\n') && !deadline.hasExpired()) {
        if (!socket.waitForReadyRead(std::min<qint64>(100, deadline.remainingTime())) &&
            socket.state() != QLocalSocket::ConnectedState) {
            break;
        }
        answer += socket.readAll();
    }
    answer += socket.readAll();
    return answer == reply;
}

}  // namespace

SingleInstance::SingleInstance() : socketPath_(chooseSocketPath()) {}

SingleInstance::~SingleInstance()
{
    server_.close();  // Removes the socket file before the lock is released.
}

SingleInstance::Role SingleInstance::start(int timeoutMs)
{
    if (socketPath_.isEmpty()) {
        error_ = QStringLiteral("no private directory for the launch socket");
        return Role::Standalone;
    }
    lock_ = std::make_unique<QLockFile>(socketPath_ + QStringLiteral(".lock"));
    // Keep the lock for the whole run: only a dead holder makes it stale.
    lock_->setStaleLockTime(0);

    const QDeadlineTimer deadline(timeoutMs);
    for (;;) {
        if (lock_->tryLock(0)) {
            // Holding the lock means any existing socket is a stale endpoint.
            QLocalServer::removeServer(socketPath_);
            server_.setSocketOptions(QLocalServer::UserAccessOption);
            if (!server_.listen(socketPath_)) {
                error_ = server_.errorString();
                return Role::Standalone;
            }
            connect(&server_, &QLocalServer::newConnection, this,
                    &SingleInstance::acceptConnections);
            return Role::Primary;
        }
        if (lock_->error() != QLockFile::LockFailedError) {
            error_ = QStringLiteral("cannot create the launch lock beside %1").arg(socketPath_);
            return Role::Standalone;
        }
        // Another process holds the lock. It may still be starting (not yet
        // listening) or quitting (lock about to be released): keep trying both.
        if (requestActivation(socketPath_, deadline)) {
            return Role::Activated;
        }
        if (deadline.hasExpired()) {
            error_ = QStringLiteral("a running Sumshade did not answer at %1").arg(socketPath_);
            return Role::Unresponsive;
        }
        QThread::msleep(50);
    }
}

void SingleInstance::setActivationHandler(std::function<void()> handler)
{
    handler_ = std::move(handler);
    if (pending_ && handler_) {
        pending_ = false;
        handler_();
    }
}

void SingleInstance::acceptConnections()
{
    while (auto* socket = server_.nextPendingConnection()) {
        connect(socket, &QLocalSocket::disconnected, socket, &QObject::deleteLater);
        if (!sameUser(*socket)) {
            socket->abort();
            continue;
        }
        connect(socket, &QLocalSocket::readyRead, this, [this, socket] {
            if (!socket->canReadLine()) {
                if (socket->bytesAvailable() > 64) {
                    socket->abort();
                }
                return;
            }
            const bool valid = socket->readLine() == request;
            if (valid) {
                activate();
                socket->write(reply);
            }
            socket->disconnectFromServer();
        });
    }
}

void SingleInstance::activate()
{
    if (handler_) {
        handler_();
    } else {
        pending_ = true;
    }
}

}  // namespace sumshade::launch
