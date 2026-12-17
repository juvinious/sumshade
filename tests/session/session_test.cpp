#include "app/session/session.hpp"

#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QScopeGuard>
#include <QTemporaryDir>
#include <QtTest>

#include <cmath>
#include <initializer_list>
#include <limits>

namespace {

using sumshade::Session;
using K = calc::Key;

QString sessionFile(const QString& directory) {
    return QDir(directory).filePath(QStringLiteral("session.json"));
}

void press(Session& session, std::initializer_list<K> keys) {
    for (const auto key : keys) {
        session.calculator().press(key);
        QVERIFY(session.afterKey(key));
    }
}

} // namespace

class SessionTest : public QObject {
    Q_OBJECT

private slots:
    void roundTripUnfinishedCalculation();
    void roundTripFullAccumulatorRange();
    void historyOnlyIncludesCompletedCalculations();
    void historyPreservesResultFormatting();
    void historyIsBounded();
    void clearSavesImmediately();
    void missingSession();
    void invalidSession_data();
    void invalidSession();
    void writeFailureDoesNotStopCalculation();
    void replacesSavedFile();
    void defaultStatePath();
};

void SessionTest::roundTripUnfinishedCalculation() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    long double unrounded = 0;
    {
        Session original(directory.path());
        press(original, {K::Digit1, K::Divide, K::Digit3, K::Equals, K::Multiply});
        unrounded = original.calculator().snapshot().value;
    }
    {
        Session restored(directory.path());
        QVERIFY(restored.load());
        QCOMPARE(restored.calculator().display(), "0.333333333333333");
        QVERIFY(restored.calculator().snapshot().value == unrounded);
        QCOMPARE(restored.recentResults(), QStringList{QStringLiteral("0.333333333333333")});
        press(restored, {K::Digit3, K::Decimal});
    }
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "3.");
    QVERIFY(restored.calculator().snapshot().value == unrounded);
    press(restored, {K::Equals});
    QCOMPARE(restored.calculator().display(), "1");
    const QStringList expected{QStringLiteral("0.333333333333333"), QStringLiteral("1")};
    QCOMPARE(restored.recentResults(), expected);
}

void SessionTest::roundTripFullAccumulatorRange() {
    using Calculator = calc::Calculator;
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    for (const auto value : {std::numeric_limits<long double>::max(),
                             std::numeric_limits<long double>::denorm_min(), -0.0L}) {
        Session original(directory.path());
        QVERIFY(original.calculator().restore({Calculator::State::Entry, Calculator::Operation::Add,
                                               "0.", value}));
        press(original, {K::Backspace});
        Session restored(directory.path());
        QVERIFY(restored.load());
        const auto restoredValue = restored.calculator().snapshot().value;
        QVERIFY(restoredValue == value);
        QCOMPARE(std::signbit(restoredValue), std::signbit(value));
    }
}

void SessionTest::historyOnlyIncludesCompletedCalculations() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Equals, K::Digit2, K::Equals, K::Multiply, K::Equals, K::Equals});
    QVERIFY(session.recentResults().isEmpty());
    press(session, {K::Multiply, K::Digit3, K::Add, K::Digit0, K::Equals, K::Equals});
    const QStringList expected{QStringLiteral("6"), QStringLiteral("6")};
    QCOMPARE(session.recentResults(), expected);
    press(session, {K::Divide, K::Digit0, K::Equals, K::Digit9});
    QCOMPARE(session.recentResults(), expected);

    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "Error");
    QCOMPARE(restored.recentResults(), expected);
    press(restored, {K::Digit9});
    QCOMPARE(restored.calculator().display(), "Error");
}

void SessionTest::historyPreservesResultFormatting() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Digit1, K::Divide, K::Digit7, K::Digit7, K::Digit7, K::Digit7, K::Equals,
                    K::Divide, K::Digit1, K::Digit0, K::Equals,
                    K::Multiply, K::Digit0, K::Equals, K::Subtract, K::Digit1, K::Equals});
    const QStringList expected{QStringLiteral("0.000128584287000129"),
                               QStringLiteral("1.28584287000129e-05"),
                               QStringLiteral("0"), QStringLiteral("-1")};
    QCOMPARE(session.recentResults(), expected);
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.recentResults(), expected);
}

void SessionTest::historyIsBounded() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    constexpr int overflow = 5;
    for (int i = 0; i < Session::historyLimit + overflow; ++i) {
        press(session, {K::Add, K::Digit1, K::Equals});
    }
    QCOMPARE(session.recentResults().size(), Session::historyLimit);
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.recentResults().size(), Session::historyLimit);
    for (int i = 0; i < Session::historyLimit; ++i) {
        QCOMPARE(restored.recentResults().at(i), QString::number(i + overflow + 1));
    }
}

void SessionTest::clearSavesImmediately() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Digit5, K::Add, K::Digit3, K::Equals, K::Divide, K::Digit2});
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.recentResults(), QStringList{QStringLiteral("8")});
    QCOMPARE(restored.calculator().display(), "2");

    // Load again while the session that handled Clear is still alive.
    press(session, {K::Clear});
    QVERIFY(restored.load());
    QVERIFY(restored.recentResults().isEmpty());
    const auto snapshot = restored.calculator().snapshot();
    QCOMPARE(snapshot.display, "0");
    QVERIFY(snapshot.value == 0 && snapshot.state == calc::Calculator::State::Value &&
            snapshot.pending == calc::Calculator::Operation::None);
    press(restored, {K::Digit4, K::Equals});
    QCOMPARE(restored.calculator().display(), "4");
    QVERIFY(restored.recentResults().isEmpty());
}

void SessionTest::missingSession() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const auto stateDirectory = QDir(directory.path()).filePath(QStringLiteral("new/nested"));
    Session session(stateDirectory);
    QVERIFY(!session.load());
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentResults().isEmpty());
    QVERIFY(!QFile::exists(stateDirectory));
    press(session, {K::Digit4});
    QVERIFY(QFile::exists(sessionFile(stateDirectory)));
}

void SessionTest::invalidSession_data() {
    QTest::addColumn<QByteArray>("contents");
    const QByteArray validState = R"({"state":"value","pending":"none","value":"2","display":"2"})";
    const auto document = [](const QByteArray& version, const QByteArray& state,
                             const QByteArray& history) {
        return "{\"version\":" + version + ",\"calculator\":" + state +
               ",\"recentResults\":" + history + "}";
    };
    const auto changed = [&validState](const QByteArray& from, const QByteArray& to) {
        auto state = validState;
        return state.replace(from, to);
    };
    QTest::newRow("truncated") << QByteArray(R"({"version":1,)");
    QTest::newRow("wrong-root-type") << QByteArray("[]");
    QTest::newRow("missing-fields") << QByteArray(R"({"version":1})");
    QTest::newRow("unsupported-version") << document("2", validState, "[]");
    QTest::newRow("non-integral-version") << document("1.5", validState, "[]");
    QTest::newRow("unknown-state")
        << document("1", changed(R"("state":"value")", R"("state":"unknown")"), "[]");
    QTest::newRow("unknown-operator") << document("1", changed("none", "modulo"), "[]");
    QTest::newRow("inconsistent-pending") << document("1", changed("none", "add"), "[]");
    QTest::newRow("inconsistent-display")
        << document("1", changed(R"("display":"2")", R"("display":"3")"), "[]");
    QTest::newRow("value-not-string")
        << document("1", changed(R"("value":"2")", R"("value":2)"), "[]");
    QTest::newRow("nonfinite-value")
        << document("1", changed(R"("value":"2")", R"("value":"inf")"), "[]");
    QTest::newRow("trailing-garbage-value")
        << document("1", changed(R"("value":"2")", R"("value":"2junk")"), "[]");
    QTest::newRow("history-not-array") << document("1", validState, "null");
    QTest::newRow("history-invalid-entry") << document("1", validState, R"(["2","Error"])");
    QByteArray tooManyResults("[");
    for (int i = 0; i < Session::historyLimit; ++i) {
        tooManyResults += "\"2\",";
    }
    QTest::newRow("history-too-long") << document("1", validState, tooManyResults + "\"2\"]");
    QTest::newRow("file-too-big") << (document("1", validState, "[]") + QByteArray(16384, ' '));
}

void SessionTest::invalidSession() {
    QFETCH(QByteArray, contents);
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Digit2, K::Add, K::Digit3, K::Equals});
    QFile file(sessionFile(directory.path()));
    QVERIFY(file.open(QIODevice::WriteOnly));
    QCOMPARE(file.write(contents), contents.size());
    file.close();

    QVERIFY(!session.load());
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentResults().isEmpty());
    press(session, {K::Digit3, K::Add, K::Digit4, K::Equals});
    QCOMPARE(session.calculator().display(), "7");
    QVERIFY(session.load());
    QCOMPARE(session.recentResults(), QStringList{QStringLiteral("7")});
}

void SessionTest::writeFailureDoesNotStopCalculation() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    // A directory where the file should be makes saving fail even as root.
    const auto path = sessionFile(directory.path());
    QVERIFY(QDir().mkdir(path));
    Session session(directory.path());
    QVERIFY(!session.load());
    for (const auto key : {K::Digit8, K::Subtract, K::Digit3, K::Equals}) {
        session.calculator().press(key);
        QVERIFY(!session.afterKey(key));
    }
    QCOMPARE(session.calculator().display(), "5");
    QCOMPARE(session.recentResults(), QStringList{QStringLiteral("5")});
    QVERIFY(QFileInfo(path).isDir());

    session.calculator().press(K::Clear);
    QVERIFY(!session.afterKey(K::Clear));
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentResults().isEmpty());

    QVERIFY(QDir().rmdir(path));
    press(session, {K::Digit6});
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "6");
    QVERIFY(restored.recentResults().isEmpty());
}

void SessionTest::replacesSavedFile() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Digit4});
    QFile before(sessionFile(directory.path()));
    QVERIFY(before.open(QIODevice::ReadOnly));
    press(session, {K::Digit2});
    QFile after(sessionFile(directory.path()));
    QVERIFY(after.open(QIODevice::ReadOnly));
    QVERIFY(before.readAll().contains(R"("display":"4")"));
    QVERIFY(after.readAll().contains(R"("display":"42")"));
}

void SessionTest::defaultStatePath() {
    const QTemporaryDir home;
    const QTemporaryDir xdg;
    QVERIFY(home.isValid() && xdg.isValid());
    const auto oldHome = qgetenv("HOME");
    const auto oldXdg = qgetenv("XDG_STATE_HOME");
    const auto restoreEnv = qScopeGuard([&] {
        oldHome.isNull() ? qunsetenv("HOME") : qputenv("HOME", oldHome);
        oldXdg.isNull() ? qunsetenv("XDG_STATE_HOME") : qputenv("XDG_STATE_HOME", oldXdg);
    });
    QVERIFY(qputenv("HOME", QFile::encodeName(home.path())));
    QVERIFY(qputenv("XDG_STATE_HOME", QFile::encodeName(xdg.path())));
    Session explicitXdg;
    press(explicitXdg, {K::Digit1});
    const auto fallback = sessionFile(home.filePath(QStringLiteral(".local/state/sumshade")));
    QVERIFY(QFile::exists(sessionFile(xdg.filePath(QStringLiteral("sumshade")))));
    QVERIFY(!QFile::exists(fallback));
    Session restoredXdg;
    QVERIFY(restoredXdg.load());
    QCOMPARE(restoredXdg.calculator().display(), "1");

    const auto relativeXdg = QDir::current().relativeFilePath(xdg.filePath(QStringLiteral("relative")));
    QVERIFY(qputenv("XDG_STATE_HOME", QFile::encodeName(relativeXdg)));
    Session relativeIgnored;
    press(relativeIgnored, {K::Digit2});
    QVERIFY(QFile::exists(fallback));
    QVERIFY(!QFile::exists(xdg.filePath(QStringLiteral("relative"))));

    QVERIFY(qputenv("XDG_STATE_HOME", ""));
    Session emptyXdg;
    QVERIFY(emptyXdg.load());
    QCOMPARE(emptyXdg.calculator().display(), "2");
    QVERIFY(qunsetenv("XDG_STATE_HOME"));
    Session unsetXdg;
    QVERIFY(unsetXdg.load());
    QCOMPARE(unsetXdg.calculator().display(), "2");
}

QTEST_GUILESS_MAIN(SessionTest)
#include "session_test.moc"
