#pragma once

#include <functional>
#include <memory>

#include <QLocalServer>
#include <QObject>
#include <QString>

class QLockFile;

namespace sumshade::launch {

// Keeps one Sumshade calculator per user and graphical session. The first
// process holds a lock file and serves a user-only local socket; a repeat
// launch asks it to show or raise its calculator and then exits.
//
// The endpoint is scoped by user ID, XDG_RUNTIME_DIR and the Wayland or X11
// display, so other sessions (or private test displays) get separate
// instances. Raising is a request: the compositor decides about focus.
class SingleInstance final : public QObject {
public:
    enum class Role {
        Primary,      // This process owns the endpoint and should start normally.
        Activated,    // An existing instance acknowledged the request; exit now.
        Standalone,   // No private endpoint is available; start without one.
        Unresponsive  // A live instance holds the lock but never answered.
    };

    SingleInstance();
    ~SingleInstance() override;

    // Call after QCoreApplication exists and before loading session state or
    // creating windows. Waits up to timeoutMs for a starting or quitting peer.
    Role start(int timeoutMs = 5000);

    // Called (in the event loop) for each accepted request. Requests that
    // arrive before a handler is installed are delivered when it is set.
    void setActivationHandler(std::function<void()> handler);

    QString socketPath() const { return socketPath_; }
    QString errorString() const { return error_; }

private:
    void acceptConnections();
    void activate();

    QString socketPath_;
    QString error_;
    std::unique_ptr<QLockFile> lock_;
    QLocalServer server_;
    std::function<void()> handler_;
    bool pending_ = false;
};

}  // namespace sumshade::launch
