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

using sumshade::HistoryEntry;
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

HistoryEntry paired(const char* expression, const char* result) {
    return {QString::fromLatin1(expression), QString::fromLatin1(result)};
}

void expectHistory(const Session& session, std::initializer_list<HistoryEntry> expected) {
    const auto& history = session.recentHistory();
    QCOMPARE(history.size(), qsizetype(expected.size()));
    qsizetype i = 0;
    for (const auto& entry : expected) {
        QCOMPARE(history.at(i).expression, entry.expression);
        QCOMPARE(history.at(i).result, entry.result);
        ++i;
    }
}

} // namespace

class SessionTest : public QObject {
    Q_OBJECT

private slots:
    void roundTripUnfinishedCalculation();
    void roundTripLongExpression();
    void roundTripFullAccumulatorRange();
    void legacySessionMigratesWithoutInventingExpressions();
    void oldV2HistoryDefaultsToPreserved_data();
    void oldV2HistoryDefaultsToPreserved();
    void resetPreferenceRoundTrip();
    void historyOnlyIncludesCompletedCalculations();
    void historyPreservesResultFormatting();
    void historyIsBounded();
    void clearSavesImmediately_data();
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
        QCOMPARE(restored.calculator().calculationDisplay(), "0.333333333333333*");
        QVERIFY(restored.calculator().snapshot().value == unrounded);
        expectHistory(restored, {paired("1/3", "0.333333333333333")});
        press(restored, {K::Digit3, K::Decimal, K::Add});
        QCOMPARE(restored.calculator().calculationDisplay(), "0.333333333333333*3.+");
    }
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().calculationDisplay(), "0.333333333333333*3.+");
    QVERIFY(restored.calculator().snapshot().value == unrounded);
    press(restored, {K::Digit0, K::Decimal});
    QCOMPARE(restored.calculator().calculationDisplay(), "0.333333333333333*3.+0.");
    press(restored, {K::Equals});
    QCOMPARE(restored.calculator().display(), "1");
    expectHistory(restored, {paired("1/3", "0.333333333333333"),
                             paired("0.333333333333333*3.+0.", "1")});
}

void SessionTest::roundTripLongExpression() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    constexpr int additions = 17000;
    const auto expression = QStringLiteral("1") + QStringLiteral("+1").repeated(additions);
    {
        Session session(directory.path());
        auto& calculator = session.calculator();
        // Save the final key only to quickly create a sizable pending snapshot.
        calculator.press(K::Digit1);
        for (int i = 0; i < additions; ++i) {
            calculator.press(K::Add);
            calculator.press(K::Digit1);
        }
        QVERIFY(session.afterKey(K::Digit1));
        QVERIFY(QFileInfo(sessionFile(directory.path())).size() > 8192);
    }
    {
        Session restored(directory.path());
        QVERIFY(restored.load());
        QCOMPARE(QString::fromStdString(restored.calculator().calculationDisplay()), expression);
        QVERIFY(restored.recentHistory().isEmpty());
        press(restored, {K::Equals});
    }
    Session restored(directory.path());
    QVERIFY(restored.load());
    const auto result = QString::number(additions + 1);
    QCOMPARE(QString::fromStdString(restored.calculator().display()), result);
    expectHistory(restored, {{expression, result}});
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

void SessionTest::legacySessionMigratesWithoutInventingExpressions() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QFile file(sessionFile(directory.path()));
    QVERIFY(file.open(QIODevice::WriteOnly));
    const QByteArray legacy = R"({
        "version": 1,
        "calculator": {"state":"entry", "pending":"multiply", "value":"5", "display":"2."},
        "recentResults": ["-4", "1.28584287000129e-05"]
    })";
    QCOMPARE(file.write(legacy), legacy.size());
    file.close();

    Session session(directory.path());
    QVERIFY(session.load());
    QVERIFY(!session.clearSavedHistoryOnReset());
    QCOMPARE(session.calculator().calculationDisplay(), "5*2.");
    const HistoryEntry first{std::nullopt, QStringLiteral("-4")};
    const HistoryEntry second{std::nullopt, QStringLiteral("1.28584287000129e-05")};
    expectHistory(session, {first, second});
    press(session, {K::Equals});
    expectHistory(session, {first, second, paired("5*2.", "10")});

    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "10");
    QVERIFY(!restored.clearSavedHistoryOnReset());
    press(restored, {K::Clear});
    QCOMPARE(restored.calculator().display(), "0");
    expectHistory(restored, {first, second, paired("5*2.", "10")});
}

void SessionTest::oldV2HistoryDefaultsToPreserved_data() {
    QTest::addColumn<QByteArray>("preferenceField");
    QTest::newRow("missing") << QByteArray();
    QTest::newRow("non-boolean") << QByteArray(R"(,"clearSavedHistoryOnReset":"true")");
}

void SessionTest::oldV2HistoryDefaultsToPreserved() {
    QFETCH(QByteArray, preferenceField);
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    QFile file(sessionFile(directory.path()));
    QVERIFY(file.open(QIODevice::WriteOnly));
    const auto contents = QByteArray(R"({
        "version": 2,
        "calculator": {"state":"value", "pending":"none", "value":"3", "display":"3", "prefix":[]},
        "recentHistory": [{"result":"-4"}, {"expression":"1+2", "result":"3"}]
    )") + preferenceField + '}';
    QCOMPARE(file.write(contents), contents.size());
    file.close();

    Session session(directory.path());
    QVERIFY(session.load());
    QVERIFY(!session.clearSavedHistoryOnReset());
    QCOMPARE(session.calculator().display(), "3");
    const std::initializer_list<HistoryEntry> expected{
        {std::nullopt, QStringLiteral("-4")}, paired("1+2", "3"),
    };
    expectHistory(session, expected);
    press(session, {K::Clear});
    QVERIFY(session.load());
    QCOMPARE(session.calculator().display(), "0");
    expectHistory(session, expected);
}

void SessionTest::resetPreferenceRoundTrip() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const auto completed = paired("4+5", "9");
    {
        Session session(directory.path());
        QVERIFY(!session.clearSavedHistoryOnReset());
        press(session, {K::Digit4, K::Add, K::Digit5, K::Equals, K::Digit7, K::Multiply});
        QVERIFY(session.setClearSavedHistoryOnReset(true));
        QCOMPARE(session.calculator().calculationDisplay(), "7*");
        expectHistory(session, {completed});
    }
    {
        Session session(directory.path());
        QVERIFY(session.load());
        QVERIFY(session.clearSavedHistoryOnReset());
        QCOMPARE(session.calculator().calculationDisplay(), "7*");
        expectHistory(session, {completed});
        QVERIFY(session.setClearSavedHistoryOnReset(false));
        expectHistory(session, {completed});
    }
    Session restored(directory.path());
    QVERIFY(restored.load());
    QVERIFY(!restored.clearSavedHistoryOnReset());
    QCOMPARE(restored.calculator().calculationDisplay(), "7*");
    expectHistory(restored, {completed});
}

void SessionTest::historyOnlyIncludesCompletedCalculations() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Equals, K::Digit2, K::Equals, K::Multiply, K::Equals, K::Equals});
    QVERIFY(session.recentHistory().isEmpty());
    press(session, {K::Multiply, K::Digit3, K::Add, K::Digit0});
    QCOMPARE(session.calculator().calculationDisplay(), "2*3+0");
    QVERIFY(session.recentHistory().isEmpty());
    press(session, {K::Equals, K::Equals});
    const auto completed = paired("2*3+0", "6");
    expectHistory(session, {completed});
    press(session, {K::Divide, K::Digit0, K::Equals, K::Digit9});
    expectHistory(session, {completed});

    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "Error");
    expectHistory(restored, {completed});
    QVERIFY(!restored.calculator().completion());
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
    const std::initializer_list<HistoryEntry> expected{
        paired("1/7777", "0.000128584287000129"),
        paired("0.000128584287000129/10", "1.28584287000129e-05"),
        paired("1.28584287000129e-05*0", "0"), paired("0-1", "-1"),
    };
    expectHistory(session, expected);
    Session restored(directory.path());
    QVERIFY(restored.load());
    expectHistory(restored, expected);
}

void SessionTest::historyIsBounded() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    constexpr int overflow = 5;
    for (int i = 0; i < Session::historyLimit + overflow; ++i) {
        press(session, {K::Add, K::Digit1, K::Equals});
    }
    QCOMPARE(session.recentHistory().size(), Session::historyLimit);
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.recentHistory().size(), Session::historyLimit);
    for (int i = 0; i < Session::historyLimit; ++i) {
        const auto& entry = restored.recentHistory().at(i);
        QCOMPARE(entry.expression, std::optional{QString::number(i + overflow) + QStringLiteral("+1")});
        QCOMPARE(entry.result, QString::number(i + overflow + 1));
    }
}

void SessionTest::clearSavesImmediately_data() {
    QTest::addColumn<bool>("clearHistory");
    QTest::newRow("default") << false;
    QTest::newRow("opted-in") << true;
}

void SessionTest::clearSavesImmediately() {
    QFETCH(bool, clearHistory);
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    if (clearHistory) {
        QVERIFY(session.setClearSavedHistoryOnReset(true));
    }
    press(session, {K::Digit5, K::Add, K::Digit3, K::Equals, K::Divide, K::Digit2});
    Session restored(directory.path());
    QVERIFY(restored.load());
    const auto completed = paired("5+3", "8");
    expectHistory(restored, {completed});
    QCOMPARE(restored.calculator().calculationDisplay(), "8/2");

    // Load again while the session that handled Clear is still alive.
    press(session, {K::Clear});
    const auto expectAfterClear = [&](const Session& checked) {
        if (clearHistory) {
            QVERIFY(checked.recentHistory().isEmpty());
        } else {
            expectHistory(checked, {completed});
        }
    };
    expectAfterClear(session);
    QVERIFY(restored.load());
    QCOMPARE(restored.clearSavedHistoryOnReset(), clearHistory);
    expectAfterClear(restored);
    const auto snapshot = restored.calculator().snapshot();
    QCOMPARE(snapshot.display, "0");
    QVERIFY(snapshot.value == 0 && snapshot.state == calc::Calculator::State::Value &&
            snapshot.pending == calc::Calculator::Operation::None && snapshot.prefix.empty());
    press(restored, {K::Digit4, K::Equals});
    QCOMPARE(restored.calculator().display(), "4");
    expectAfterClear(restored);
}

void SessionTest::missingSession() {
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    const auto stateDirectory = QDir(directory.path()).filePath(QStringLiteral("new/nested"));
    Session session(stateDirectory);
    QVERIFY(!session.load());
    QVERIFY(!session.clearSavedHistoryOnReset());
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentHistory().isEmpty());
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
    QTest::newRow("unsupported-version") << document("3", validState, "[]");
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

    const QByteArray v2State = R"({"state":"value","pending":"none","value":"2","display":"2","prefix":[]})";
    const auto v2 = [](const QByteArray& state, const QByteArray& history) {
        return "{\"version\":2,\"calculator\":" + state + ",\"recentHistory\":" + history + "}";
    };
    QTest::newRow("missing-prefix") << v2(validState, "[]");
    QTest::newRow("missing-pending-operand") << v2(
        R"({"state":"entry","pending":"add","value":"2","display":"3","prefix":[]})", "[]");
    QTest::newRow("prefix-invalid-operation") << v2(
        R"({"state":"entry","pending":"add","value":"2","display":"3",
            "prefix":[{"text":"2","followedBy":"none"}]})", "[]");
    QTest::newRow("pair-without-result") << v2(v2State, R"([{"expression":"1+1"}])");
    QTest::newRow("pair-invalid-expression") << v2(v2State, R"([{"expression":"not input","result":"2"}])");
    QTest::newRow("pair-nonstring-expression") << v2(v2State, R"([{"expression":null,"result":"2"}])");
}

void SessionTest::invalidSession() {
    QFETCH(QByteArray, contents);
    const QTemporaryDir directory;
    QVERIFY(directory.isValid());
    Session session(directory.path());
    press(session, {K::Digit2, K::Add, K::Digit3, K::Equals});
    QVERIFY(session.setClearSavedHistoryOnReset(true));
    QFile file(sessionFile(directory.path()));
    QVERIFY(file.open(QIODevice::WriteOnly));
    QCOMPARE(file.write(contents), contents.size());
    file.close();

    QVERIFY(!session.load());
    QVERIFY(!session.clearSavedHistoryOnReset());
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentHistory().isEmpty());
    press(session, {K::Digit3, K::Add, K::Digit4, K::Equals});
    QCOMPARE(session.calculator().display(), "7");
    QVERIFY(session.load());
    expectHistory(session, {paired("3+4", "7")});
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
    QVERIFY(QFileInfo(path).isDir());
    QVERIFY(!session.setClearSavedHistoryOnReset(true));
    QVERIFY(session.clearSavedHistoryOnReset());
    expectHistory(session, {paired("8-3", "5")});

    session.calculator().press(K::Clear);
    QVERIFY(!session.afterKey(K::Clear));
    QCOMPARE(session.calculator().display(), "0");
    QVERIFY(session.recentHistory().isEmpty());

    QVERIFY(QDir().rmdir(path));
    press(session, {K::Digit6});
    Session restored(directory.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.calculator().display(), "6");
    QVERIFY(restored.recentHistory().isEmpty());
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
