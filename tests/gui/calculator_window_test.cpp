#include "app/calculator_window.hpp"
#include "app/session/session.hpp"
#include "app/tray/tray.hpp"

#include <QClipboard>
#include <QDesktopServices>
#include <QFile>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QScopeGuard>
#include <QTemporaryDir>
#include <QTimer>
#include <QUrl>
#include <QtTest>

#include <utility>

namespace {

QPushButton* findButton(const CalculatorWindow& window, const QString& text)
{
    for (auto* button : window.findChildren<QPushButton*>()) {
        if (button->text() == text) {
            return button;
        }
    }
    return nullptr;
}

QAction* findAction(const QMenu& menu, const QString& text)
{
    for (auto* action : menu.actions()) {
        if (action->text() == text) {
            return action;
        }
    }
    return nullptr;
}

QAction* clearHistoryAction(const QMenu& trayMenu)
{
    const auto* configuration = findAction(trayMenu, QStringLiteral("Configuration"));
    if (!configuration || !configuration->menu()) {
        return nullptr;
    }
    return findAction(*configuration->menu(), QStringLiteral("Also clear saved history with AC / Delete"));
}

QString buttonLabel(QChar key)
{
    switch (key.unicode()) {
    case '-':
        return QStringLiteral("−");
    case '*':
        return QStringLiteral("×");
    case '/':
        return QStringLiteral("÷");
    default:
        return QString(key);
    }
}

}  // namespace

class CalculatorWindowTest : public QObject {
    Q_OBJECT

private slots:
    void showsSumshadeName();
    void arithmetic_data();
    void arithmetic();
    void evaluatesFullExpression_data();
    void evaluatesFullExpression();
    void editingAndDismissalWhileButtonFocused();
    void divideByZeroAndRecover();
    void loadedCalculatorAndPressCallback();
    void longExpressionStaysCopyable();
    void preloadedDisplayExceedsLineEditDefaultLimit();
    void framelessDismissal();
    void overlayDismissal_data();
    void overlayDismissal();
    void simulatedTrayLifecycle_data();
    void simulatedTrayLifecycle();
    void trayHistoryCopiesLegacyResultAndFullPair();
    void trayResetPreferenceReloads();
    void resetAndCharacterDeletion_data();
    void resetAndCharacterDeletion();
    void simulatedTrayAbout();

public slots:
    void captureBrowserUrl(const QUrl& url) { browserUrl_ = url; }

private:
    QUrl browserUrl_;
};

void CalculatorWindowTest::showsSumshadeName()
{
    CalculatorWindow window;
    window.showAtStartup();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QCOMPARE(window.windowTitle(), QStringLiteral("Sumshade"));
    auto* title = window.findChild<QLabel*>(QStringLiteral("cardTitle"));
    QVERIFY(title && title->isVisible());
    QCOMPARE(title->text(), window.windowTitle());
}

void CalculatorWindowTest::arithmetic_data()
{
    QTest::addColumn<QString>("input");
    QTest::addColumn<QString>("expected");
    QTest::newRow("add-integer") << QStringLiteral("2+3") << QStringLiteral("5");
    QTest::newRow("add-decimal") << QStringLiteral("0.5+2.25") << QStringLiteral("2.75");
    QTest::newRow("subtract-integer") << QStringLiteral("9-4") << QStringLiteral("5");
    QTest::newRow("subtract-decimal") << QStringLiteral("3.5-1.25") << QStringLiteral("2.25");
    QTest::newRow("multiply-integer") << QStringLiteral("6*7") << QStringLiteral("42");
    QTest::newRow("multiply-decimal") << QStringLiteral("7.5*0.5") << QStringLiteral("3.75");
    QTest::newRow("divide-integer") << QStringLiteral("8/2") << QStringLiteral("4");
    QTest::newRow("divide-decimal") << QStringLiteral("7.5/2.5") << QStringLiteral("3");
}

void CalculatorWindowTest::arithmetic()
{
    QFETCH(QString, input);
    QFETCH(QString, expected);
    CalculatorWindow window;
    window.showAtStartup();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(display);
    QVERIFY(display->isVisible());
    QCOMPARE(display->text(), QStringLiteral("0"));

    QString entered;
    for (auto key : input) {
        auto* button = findButton(window, buttonLabel(key));
        QVERIFY(button);
        QVERIFY(button->isVisible());
        QTest::mouseClick(button, Qt::LeftButton);
        entered += key;
        QCOMPARE(display->text(), entered);
    }
    auto* equals = findButton(window, QStringLiteral("="));
    QVERIFY(equals);
    QTest::mouseClick(equals, Qt::LeftButton);
    QCOMPARE(display->text(), expected);

    auto* clear = findButton(window, QStringLiteral("AC"));
    QVERIFY(clear);
    QTest::mouseClick(clear, Qt::LeftButton);
    QCOMPARE(display->text(), QStringLiteral("0"));
    entered.clear();
    for (auto key : input) {
        QTest::keyClicks(clear, QString(key));
        entered += key;
        QCOMPARE(display->text(), entered);
    }
    QTest::keyClick(clear, Qt::Key_Return);
    QCOMPARE(display->text(), expected);
}

void CalculatorWindowTest::evaluatesFullExpression_data()
{
    QTest::addColumn<Qt::Key>("submission");
    QTest::newRow("button") << Qt::Key_unknown;
    QTest::newRow("keyboard-equals") << Qt::Key_Equal;
    QTest::newRow("return") << Qt::Key_Return;
    QTest::newRow("keypad-enter") << Qt::Key_Enter;
}

void CalculatorWindowTest::evaluatesFullExpression()
{
    QFETCH(Qt::Key, submission);
    const QTemporaryDir state;
    QVERIFY(state.isValid());
    sumshade::Session session(state.path());
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        QVERIFY(session.afterKey(key));
    });
    window.showAtStartup(false);
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    auto* equals = findButton(window, QStringLiteral("="));
    QVERIFY(display && equals);

    const auto expression = QStringLiteral("5+5+20*30");
    QString entered;
    for (const auto key : expression) {
        if (submission == Qt::Key_unknown) {
            auto* button = findButton(window, buttonLabel(key));
            QVERIFY(button);
            QTest::mouseClick(button, Qt::LeftButton);
        } else {
            QTest::keyClicks(display, QString(key));
        }
        entered += key;
        QCOMPARE(display->text(), entered);
        QVERIFY(session.recentHistory().isEmpty());
    }

    const auto submit = [&] {
        if (submission == Qt::Key_unknown) {
            QTest::mouseClick(equals, Qt::LeftButton);
        } else {
            QTest::keyClick(display, submission,
                            submission == Qt::Key_Enter ? Qt::KeypadModifier : Qt::NoModifier);
        }
    };
    submit();
    QCOMPARE(display->text(), QStringLiteral("610"));
    submit(); // Repeated submission must not add a second pair.
    QCOMPARE(session.recentHistory().size(), 1);
    QCOMPARE(session.recentHistory().first().expression, std::optional{expression});
    QCOMPARE(session.recentHistory().first().result, display->text());
}

void CalculatorWindowTest::editingAndDismissalWhileButtonFocused()
{
    CalculatorWindow window;
    window.showAtStartup();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    auto* button = findButton(window, QStringLiteral("8"));
    auto* backspace = findButton(window, QStringLiteral("⌫"));
    QVERIFY(display);
    QVERIFY(button);
    QVERIFY(backspace);

    QTest::mouseClick(button, Qt::LeftButton);
    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(button));
    QTest::keyClick(button, Qt::Key_Comma, Qt::KeypadModifier);
    QTest::keyClick(button, Qt::Key_5, Qt::KeypadModifier);
    QCOMPARE(display->text(), QStringLiteral("8.5"));
    QTest::keyClick(button, Qt::Key_Backspace);
    QCOMPARE(display->text(), QStringLiteral("8."));
    QTest::mouseClick(backspace, Qt::LeftButton);
    QCOMPARE(display->text(), QStringLiteral("8"));

    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(backspace));
    QTest::keyClick(backspace, Qt::Key_Plus, Qt::KeypadModifier);
    QTest::keyClick(backspace, Qt::Key_2, Qt::KeypadModifier);
    QTest::keyClick(backspace, Qt::Key_Enter, Qt::KeypadModifier);
    QCOMPARE(display->text(), QStringLiteral("10"));
    QTest::keyClick(backspace, Qt::Key_Delete);
    QCOMPARE(display->text(), QStringLiteral("0"));
    QTest::keyClick(backspace, Qt::Key_Escape);
    QVERIFY(!window.isVisible());
}

void CalculatorWindowTest::divideByZeroAndRecover()
{
    const QTemporaryDir state;
    QVERIFY(state.isValid());
    sumshade::Session session(state.path());
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        QVERIFY(session.afterKey(key));
    });
    window.showAtStartup();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(display);

    QTest::keyClicks(display, QStringLiteral("4+5=1+9/0"));
    QCOMPARE(display->text(), QStringLiteral("1+9/0"));
    QCOMPARE(session.recentHistory().size(), 1);
    QTest::keyClick(display, Qt::Key_Return);
    const auto error = display->text();
    QVERIFY2(error.contains(QStringLiteral("error"), Qt::CaseInsensitive) ||
                 error.contains(QStringLiteral("zero"), Qt::CaseInsensitive),
             qPrintable(error));
    QCOMPARE(session.recentHistory().size(), 1);
    QCOMPARE(session.recentHistory().first().result, QStringLiteral("9"));
    QTest::keyClick(display, Qt::Key_C);
    QCOMPARE(display->text(), QStringLiteral("0"));
    QCOMPARE(session.recentHistory().size(), 1);
    QCOMPARE(session.recentHistory().first().result, QStringLiteral("9"));
    QTest::keyClicks(display, QStringLiteral("1+2"));
    QTest::keyClick(display, Qt::Key_Return);
    QCOMPARE(display->text(), QStringLiteral("3"));
}

void CalculatorWindowTest::loadedCalculatorAndPressCallback()
{
    using calc::Key;
    calc::Calculator calculator;
    calculator.press(Key::Digit7);
    calculator.press(Key::Add);
    QList<std::pair<Key, QString>> presses;
    CalculatorWindow window(&calculator, [&](Key key) {
        presses.append({key, QString::fromStdString(calculator.display())});
    });
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    auto* equals = findButton(window, QStringLiteral("="));
    auto* clear = findButton(window, QStringLiteral("AC"));
    QVERIFY(display);
    QVERIFY(equals);
    QVERIFY(clear);
    QCOMPARE(display->text(), QStringLiteral("7+"));
    QVERIFY(presses.isEmpty());
    window.showAtStartup(false);
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QVERIFY(presses.isEmpty());
    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(display));

    QTest::keyClick(display, Qt::Key_8);
    QCOMPARE(display->text(), QStringLiteral("7+8"));
    QTest::mouseClick(equals, Qt::LeftButton);
    QCOMPARE(display->text(), QStringLiteral("15"));
    display->setFocus();
    QTest::keyClick(display, Qt::Key_A, Qt::ControlModifier);
    QTest::keyClick(display, Qt::Key_C, Qt::ControlModifier);
    QCOMPARE(QApplication::clipboard()->text(), QStringLiteral("15"));
    QCOMPARE(display->text(), QStringLiteral("15"));

    QTest::mouseClick(clear, Qt::LeftButton);
    QTest::keyClick(clear, Qt::Key_Delete);
    QCOMPARE(display->text(), QStringLiteral("0"));
    QTest::keyClick(clear, Qt::Key_Escape);
    QVERIFY(!window.isVisible());
    const QList<std::pair<Key, QString>> expected = {
        {Key::Digit8, QStringLiteral("8")}, {Key::Equals, QStringLiteral("15")},
        {Key::Clear, QStringLiteral("0")}, {Key::Clear, QStringLiteral("0")},
    };
    QCOMPARE(presses, expected);
}

void CalculatorWindowTest::longExpressionStaysCopyable()
{
    CalculatorWindow window;
    window.showAtStartup(false);
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(display);
    QVERIFY(display->isReadOnly());
    const QSize windowSize = window.size();
    const QSize displaySize = display->size();
    const auto expression = QStringLiteral("100") + QStringLiteral("+1").repeated(27) +
                            QStringLiteral("+23");
    QVERIFY(display->fontMetrics().horizontalAdvance(expression) > display->width());

    QTest::keyClicks(display, expression);
    QCOMPARE(display->text(), expression);
    QCOMPARE(display->cursorPosition(), expression.size());
    QCOMPARE(window.size(), windowSize);
    QCOMPARE(display->size(), displaySize);

    // Check the rendered viewport, not just the logical caret position.
    const QPoint left(0, display->height() / 2);
    const auto endIsVisible = [&] {
        (void)display->grab(); // QLineEdit updates its horizontal offset when it paints.
        const auto caret = display->inputMethodQuery(Qt::ImCursorRectangle).toRect().center();
        return display->rect().contains(caret) && display->cursorPositionAt(left) > 0;
    };
    QVERIFY(endIsVisible());

    // Navigate to the hidden start, then select and copy the whole expression.
    QTest::keyClick(display, Qt::Key_Home);
    QCOMPARE(display->cursorPosition(), 0);
    QTest::keyClick(display, Qt::Key_End, Qt::ShiftModifier);
    QCOMPARE(display->selectedText(), expression);
    QTest::keyClick(display, Qt::Key_C, Qt::ControlModifier);
    QCOMPARE(QApplication::clipboard()->text(), expression);
    QTest::keyClick(display, Qt::Key_Home);
    QTest::keyClick(display, Qt::Key_Backspace); // Calculator edit, not a cursor-based edit.
    QCOMPARE(display->text(), expression.chopped(1));
    QCOMPARE(display->cursorPosition(), expression.size() - 1);
    QVERIFY(endIsVisible());
    auto* three = findButton(window, QStringLiteral("3"));
    QVERIFY(three);
    QTest::mouseClick(three, Qt::LeftButton);
    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(three));
    QCOMPARE(display->text(), expression);
    QVERIFY(endIsVisible());
    QTest::keyClick(three, Qt::Key_Equal);
    QCOMPARE(display->text(), QStringLiteral("150"));
}

void CalculatorWindowTest::preloadedDisplayExceedsLineEditDefaultLimit()
{
    using calc::Key;
    calc::Calculator calculator;
    constexpr int additions = 17000;
    calculator.press(Key::Digit1);
    for (int i = 0; i < additions; ++i) {
        calculator.press(Key::Add);
        calculator.press(Key::Digit1);
    }
    CalculatorWindow window(&calculator);
    const auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(display);
    QCOMPARE(display->text(), QStringLiteral("1") + QStringLiteral("+1").repeated(additions));
}

void CalculatorWindowTest::framelessDismissal()
{
    int presses = 0;
    CalculatorWindow window(nullptr, [&](calc::Key) { ++presses; });
    window.showAtStartup(false);
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QVERIFY(window.windowFlags().testFlag(Qt::FramelessWindowHint));
    QVERIFY(!window.testAttribute(Qt::WA_TranslucentBackground));
    auto* card = window.findChild<QWidget*>(QStringLiteral("calculator"));
    QVERIFY(card);
    QCOMPARE(card->geometry(), window.rect());
    QCOMPARE(window.findChildren<QPushButton*>().size(), 18); // Only keypad buttons.
    QVERIFY(!window.findChild<QWidget*>(QStringLiteral("closeButton")));

    auto* clear = findButton(window, QStringLiteral("AC"));
    QVERIFY(clear);
    QTest::keyClick(window.focusWidget(), Qt::Key_Tab);
    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(clear));
    QTest::keyClick(clear, Qt::Key_Escape);
    QVERIFY(!window.isVisible());
    QCOMPARE(presses, 0);
}

void CalculatorWindowTest::overlayDismissal_data()
{
    QTest::addColumn<QString>("action");
    QTest::newRow("escape") << QStringLiteral("escape");
    QTest::newRow("backdrop") << QStringLiteral("backdrop");
}

void CalculatorWindowTest::overlayDismissal()
{
    QFETCH(QString, action);
    QList<calc::Key> presses;
    CalculatorWindow window(nullptr, [&](calc::Key key) { presses.append(key); });
    // Exercise widget layout, painting and Qt input delivery offscreen. This
    // does not select the production overlay or verify compositor behavior.
    const QRect bounds(0, 0, 640, 480);
    window.prepareOverlay(bounds, nullptr);
    window.show();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QCOMPARE(window.size(), bounds.size());
    QVERIFY(window.windowFlags().testFlag(Qt::FramelessWindowHint));
    QVERIFY(window.windowFlags().testFlag(Qt::WindowStaysOnTopHint));

    auto* card = window.findChild<QWidget*>(QStringLiteral("calculator"));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    auto* seven = findButton(window, QStringLiteral("7"));
    QVERIFY(card && display && seven);
    QCOMPARE(window.findChildren<QPushButton*>().size(), 18);
    QVERIFY(!window.findChild<QWidget*>(QStringLiteral("closeButton")));
    const auto centerOffset = card->geometry().center() - window.rect().center();
    QVERIFY(qAbs(centerOffset.x()) <= 1 && qAbs(centerOffset.y()) <= 1);
    const QPoint backdrop(4, 4);
    QVERIFY(!card->geometry().contains(backdrop));
    const auto snapshot = window.grab();
    const auto image = snapshot.toImage();
    const auto alphaAt = [&](QPoint pos) {
        return image.pixelColor(pos * snapshot.devicePixelRatio()).alpha();
    };
    QVERIFY(alphaAt(backdrop) > 0 && alphaAt(backdrop) < 255);
    QCOMPARE(alphaAt(card->geometry().center()), 255);

    auto* surface = window.windowHandle();
    const auto sevenPosition = seven->mapTo(&window, seven->rect().center());
    QTest::mouseClick(surface, Qt::LeftButton, Qt::NoModifier, sevenPosition);
    QCOMPARE(display->text(), QStringLiteral("7"));
    QCOMPARE(window.focusWidget(), static_cast<QWidget*>(seven));
    // Ignored clicks in blank card padding must not bubble into dismissal.
    QTest::mouseClick(surface, Qt::LeftButton, Qt::NoModifier,
                      card->geometry().topLeft() + QPoint(5, 5));
    QVERIFY(window.isVisible());

    if (action == QStringLiteral("escape")) {
        QTest::keyClick(surface, Qt::Key_Escape);
    } else {
        QTest::mousePress(surface, Qt::LeftButton, Qt::NoModifier, backdrop);
        QVERIFY(window.isVisible());
        QTest::mouseRelease(surface, Qt::LeftButton, Qt::NoModifier, sevenPosition);
        QVERIFY(window.isVisible());
        QCOMPARE(display->text(), QStringLiteral("7"));

        QTest::mousePress(surface, Qt::LeftButton, Qt::NoModifier, backdrop);
        QVERIFY(window.isVisible());
        QTest::mouseRelease(surface, Qt::LeftButton, Qt::NoModifier, backdrop);
    }
    QVERIFY(!window.isVisible());
    QVERIFY(!card->isVisible());
    QCOMPARE(presses, QList<calc::Key>{calc::Key::Digit7});
}

void CalculatorWindowTest::simulatedTrayLifecycle_data()
{
    QTest::addColumn<bool>("hasTrayHost");
    QTest::addColumn<bool>("backdropDismissal");
    QTest::newRow("simulated-tray-escape") << true << false;
    QTest::newRow("simulated-tray-backdrop") << true << true;
    QTest::newRow("simulated-no-tray-escape") << false << false;
    QTest::newRow("simulated-no-tray-backdrop") << false << true;
}

void CalculatorWindowTest::simulatedTrayLifecycle()
{
    QFETCH(bool, hasTrayHost);
    QFETCH(bool, backdropDismissal);
    QTemporaryDir state;
    QVERIFY(state.isValid());
    sumshade::Session session(state.path());
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        QVERIFY(session.afterKey(key));
    });
    window.showAtStartup();
    // Synthetic tray availability and activation only; offscreen does not
    // test icon registration, real clicks, or desktop focus and stacking.
    sumshade::Tray tray(window, [=] { return hasTrayHost; });
    QVERIFY(window.isVisible());
    auto* icon = tray.findChild<QSystemTrayIcon*>();
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(icon && icon->contextMenu() && display && display->isVisible());
    QVERIFY(icon->isVisible() && !icon->icon().isNull());
    auto* quit = icon->contextMenu()->actions().constLast();
    QCOMPARE(quit->text(), QStringLiteral("Quit"));

    if (backdropDismissal) {
        // Prepare the backdrop offscreen, not on an X11 compositor.
        window.hide();
        window.prepareOverlay(QRect(0, 0, 640, 480), nullptr);
        window.show();
    }
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QVERIFY(QApplication::quitOnLastWindowClosed());
    QSignalSpy lastWindowClosed(qApp, &QApplication::lastWindowClosed);
    bool quitTriggered = false;
    QTimer watchdog;
    watchdog.setSingleShot(true);
    connect(&watchdog, &QTimer::timeout, this, [] { QCoreApplication::exit(1); });
    watchdog.start(3000);
    QTimer::singleShot(0, &window, [&] {
        QTest::keyClicks(display, QStringLiteral("7+"));
        QCOMPARE(display->text(), QStringLiteral("7+"));
        if (backdropDismissal) {
            QTest::mouseClick(window.windowHandle(), Qt::LeftButton, Qt::NoModifier, QPoint(4, 4));
        } else {
            QTest::keyClick(display, Qt::Key_Escape);
        }
        QVERIFY(!window.isVisible());
        if (!hasTrayHost) {
            return; // Closing the calculator must end the actual application loop.
        }
        QCOMPARE(lastWindowClosed.count(), 0);
        icon->activated(QSystemTrayIcon::Context);
        QVERIFY(!window.isVisible());
        icon->activated(QSystemTrayIcon::Trigger);
        QVERIFY(window.isVisible());
        QVERIFY(!window.testAttribute(Qt::WA_TranslucentBackground)); // Offscreen fallback.
        QCOMPARE(display->text(), QStringLiteral("7+"));
        icon->activated(QSystemTrayIcon::Trigger); // Activation while already visible.
        for (const auto* widget : QApplication::topLevelWidgets()) {
            if (widget->isVisible()) {
                QCOMPARE(widget, static_cast<const QWidget*>(&window));
            }
        }
        QTest::keyClicks(display, QStringLiteral("8"));
        QTest::keyClick(display, Qt::Key_Return);
        QCOMPARE(display->text(), QStringLiteral("15"));
        QCOMPARE(session.recentHistory().size(), 1);
        QCOMPARE(session.recentHistory().first().expression, std::optional{QStringLiteral("7+8")});
        QCOMPARE(session.recentHistory().first().result, QStringLiteral("15"));
        QTest::keyClick(display, Qt::Key_Escape);
        QVERIFY(!window.isVisible());
        QCOMPARE(lastWindowClosed.count(), 0);
        QTimer::singleShot(0, &window, [&] {
            quitTriggered = true;
            quit->trigger();
        });
    });
    QCOMPARE(QApplication::exec(), 0);
    QCOMPARE(quitTriggered, hasTrayHost);
    QCOMPARE(lastWindowClosed.count(), hasTrayHost ? 0 : 1);
}

void CalculatorWindowTest::trayHistoryCopiesLegacyResultAndFullPair()
{
    const QTemporaryDir state;
    QVERIFY(state.isValid());
    QFile file(state.filePath(QStringLiteral("session.json")));
    QVERIFY(file.open(QIODevice::WriteOnly));
    const QByteArray legacy = R"({
        "version": 1,
        "calculator": {"state":"value", "pending":"none", "value":"0", "display":"0"},
        "recentResults": ["-4"]
    })";
    QCOMPARE(file.write(legacy), legacy.size());
    file.close();

    sumshade::Session session(state.path());
    QVERIFY(session.load());
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        QVERIFY(session.afterKey(key));
    });
    sumshade::Tray tray(window, QSystemTrayIcon::isSystemTrayAvailable,
                        sumshade::Tray::RecentHistoryProvider{[&session] {
                            return session.recentHistory();
                        }});
    auto* icon = tray.findChild<QSystemTrayIcon*>();
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(icon && icon->contextMenu() && display);
    auto* menu = icon->contextMenu();
    QVERIFY(menu->actions().size() > 2);
    auto* history = menu->actions().at(2)->menu();
    QVERIFY(history);

    // Verify the widget behavior with offscreen mouse events; this does not
    // cover real tray-host click routing.
    window.showAtStartup(false);
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    QTest::keyClicks(display, QStringLiteral("5+5+20*30+1=7+"));
    window.hide();
    const auto copy = [&](int row, Qt::MouseButton button, const QString& expected) {
        QApplication::clipboard()->setText(QStringLiteral("before copy"));
        menu->popup(QPoint(0, 0));
        history->popup(QPoint(menu->width(), 0));
        QCOMPARE(history->actions().size(), 2);
        QCOMPARE(history->actions().first()->text(), QStringLiteral("5+5+20*30+… = 611"));
        QCOMPARE(history->actions().last()->text(), QStringLiteral("-4"));
        QTest::mouseClick(history, button, Qt::NoModifier,
                          history->actionGeometry(history->actions().at(row)).center());
        QCOMPARE(QApplication::clipboard()->text(), expected);
        QVERIFY(!window.isVisible());
        QCOMPARE(display->text(), QStringLiteral("7+"));
    };
    copy(0, Qt::LeftButton, QStringLiteral("611"));
    copy(0, Qt::RightButton, QStringLiteral("5+5+20*30+1 = 611"));
    copy(1, Qt::LeftButton, QStringLiteral("-4"));
    copy(1, Qt::RightButton, QStringLiteral("-4"));
}

void CalculatorWindowTest::trayResetPreferenceReloads()
{
    const QTemporaryDir state;
    QVERIFY(state.isValid());
    {
        using K = calc::Key;
        sumshade::Session session(state.path());
        for (const auto key : {K::Digit2, K::Add, K::Digit3, K::Equals, K::Digit7, K::Multiply}) {
            session.calculator().press(key);
            QVERIFY(session.afterKey(key));
        }
    }
    // Rebuild the tray from disk between changes, as on restart. Neither the
    // initial checkmark nor toggling it should change the display or history.
    for (int launch = 0; launch < 3; ++launch) {
        const bool enabled = launch == 1;
        sumshade::Session session(state.path());
        QVERIFY(session.load());
        CalculatorWindow window(&session.calculator());
        sumshade::Tray tray(window, QSystemTrayIcon::isSystemTrayAvailable,
                            [&] { return session.recentHistory(); }, session.clearSavedHistoryOnReset(),
                            [&](bool checked) { QVERIFY(session.setClearSavedHistoryOnReset(checked)); });
        auto* icon = tray.findChild<QSystemTrayIcon*>();
        QVERIFY(icon && icon->contextMenu());
        auto* option = clearHistoryAction(*icon->contextMenu());
        auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
        QVERIFY(option && option->isCheckable() && option->isEnabled() && display);
        QCOMPARE(option->isChecked(), enabled);
        if (launch < 2) {
            option->trigger();
            QCOMPARE(option->isChecked(), !enabled);
            QCOMPARE(session.clearSavedHistoryOnReset(), !enabled);
        }
        QCOMPARE(display->text(), QStringLiteral("7*"));
        QCOMPARE(session.calculator().calculationDisplay(), "7*");
        QCOMPARE(session.recentHistory().size(), 1);
        QCOMPARE(session.recentHistory().first().expression, std::optional{QStringLiteral("2+3")});
        QCOMPARE(session.recentHistory().first().result, QStringLiteral("5"));
    }
}

void CalculatorWindowTest::resetAndCharacterDeletion_data()
{
    QTest::addColumn<Qt::Key>("resetKey");
    QTest::addColumn<bool>("clearHistory");
    QTest::addColumn<QString>("suffix");
    QTest::addColumn<QString>("beforeReset");
    const auto pending = QStringLiteral("7*8");
    const auto result = QStringLiteral("56");
    const auto error = QStringLiteral("Error");
    QTest::newRow("default-AC") << Qt::Key_unknown << false << QString() << pending;
    QTest::newRow("default-Delete") << Qt::Key_Delete << false << QString() << pending;
    QTest::newRow("default-C") << Qt::Key_C << false << QStringLiteral("/0=") << error;
    QTest::newRow("default-Clear") << Qt::Key_Clear << false << QStringLiteral("=") << result;
    QTest::newRow("opted-in-AC") << Qt::Key_unknown << true << QStringLiteral("=") << result;
    QTest::newRow("opted-in-Delete") << Qt::Key_Delete << true << QString() << pending;
    QTest::newRow("opted-in-C") << Qt::Key_C << true << QStringLiteral("/0=") << error;
    QTest::newRow("opted-in-Clear") << Qt::Key_Clear << true << QString() << pending;
}

void CalculatorWindowTest::resetAndCharacterDeletion()
{
    QFETCH(Qt::Key, resetKey);
    QFETCH(bool, clearHistory);
    QFETCH(QString, suffix);
    QFETCH(QString, beforeReset);
    const QTemporaryDir state;
    QVERIFY(state.isValid());
    sumshade::Session session(state.path());
    sumshade::Tray* activeTray = nullptr;
    CalculatorWindow window(&session.calculator(), [&](calc::Key key) {
        QVERIFY(session.afterKey(key));
        if (activeTray && key == calc::Key::Clear && session.clearSavedHistoryOnReset()) {
            activeTray->refreshVisibleHistory();
        }
    });
    window.showAtStartup(false);
    sumshade::Tray tray(window, QSystemTrayIcon::isSystemTrayAvailable,
                        [&] { return session.recentHistory(); }, session.clearSavedHistoryOnReset(),
                        [&](bool enabled) { QVERIFY(session.setClearSavedHistoryOnReset(enabled)); });
    activeTray = &tray;
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    auto* ac = findButton(window, QStringLiteral("AC"));
    auto* backspace = findButton(window, QStringLiteral("⌫"));
    auto* icon = tray.findChild<QSystemTrayIcon*>();
    QVERIFY(display && ac && backspace && icon && icon->contextMenu());
    auto* menu = icon->contextMenu();
    auto* option = clearHistoryAction(*menu);
    const auto* historyAction = findAction(*menu, QStringLiteral("History"));
    QVERIFY(option && historyAction && historyAction->menu());
    auto* history = historyAction->menu();

    QTest::keyClicks(display, QStringLiteral("2+3=7*889"));
    QVERIFY(!option->isChecked());
    if (clearHistory) {
        option->trigger();
        QVERIFY(option->isChecked());
    }
    QCOMPARE(display->text(), QStringLiteral("7*889"));
    QCOMPARE(session.recentHistory().size(), 1);
    QTest::keyClick(display, Qt::Key_Backspace);
    QCOMPARE(display->text(), QStringLiteral("7*88"));
    QCOMPARE(session.recentHistory().size(), 1);
    QTest::mouseClick(backspace, Qt::LeftButton);
    QCOMPARE(display->text(), QStringLiteral("7*8"));
    QCOMPARE(session.recentHistory().size(), 1);
    QTest::keyClicks(display, suffix);
    QCOMPARE(display->text(), beforeReset);
    QStringList expectedHistory{QStringLiteral("2+3 = 5")};
    if (suffix == QStringLiteral("=")) {
        expectedHistory.prepend(QStringLiteral("7*8 = 56"));
    }

    const auto checkMenu = [&](const QStringList& entries) {
        const auto actions = history->actions();
        if (entries.isEmpty()) {
            QCOMPARE(actions.size(), 1);
            QCOMPARE(actions.first()->text(), QStringLiteral("No recent results"));
            QVERIFY(!actions.first()->isEnabled());
        } else {
            QCOMPARE(actions.size(), entries.size());
            for (qsizetype i = 0; i < entries.size(); ++i) {
                QCOMPARE(actions.at(i)->text(), entries.at(i));
                QVERIFY(actions.at(i)->isEnabled());
            }
        }
    };
    menu->popup(QPoint(0, 0));
    history->popup(QPoint(menu->width(), 0));
    checkMenu(expectedHistory);
    // Target the widget directly offscreen while the History submenu is open.
    if (resetKey == Qt::Key_unknown) {
        QTest::mouseClick(ac, Qt::LeftButton);
    } else {
        QTest::keyClick(display, resetKey);
    }
    QCOMPARE(display->text(), QStringLiteral("0"));
    if (clearHistory) {
        expectedHistory.clear();
    }
    QVERIFY(history->isVisible());
    checkMenu(expectedHistory);
    history->hide();
    history->popup(QPoint(menu->width(), 0));
    checkMenu(expectedHistory);
    history->hide();
    menu->hide();

    sumshade::Session restored(state.path());
    QVERIFY(restored.load());
    QCOMPARE(restored.clearSavedHistoryOnReset(), clearHistory);
    QCOMPARE(restored.calculator().calculationDisplay(), "0");
    QCOMPARE(restored.recentHistory().size(), expectedHistory.size());
    for (qsizetype i = 0; i < restored.recentHistory().size(); ++i) {
        const auto& entry = restored.recentHistory().at(restored.recentHistory().size() - i - 1);
        QVERIFY(entry.expression);
        QCOMPARE(*entry.expression + QStringLiteral(" = ") + entry.result, expectedHistory.at(i));
    }
}

void CalculatorWindowTest::simulatedTrayAbout()
{
    CalculatorWindow window;
    window.showAtStartup();
    sumshade::Tray tray(window, [] { return true; }); // Simulated host.
    auto* icon = tray.findChild<QSystemTrayIcon*>();
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(icon && icon->contextMenu() && display);
    auto* menu = icon->contextMenu();
    const auto actions = menu->actions();
    QCOMPARE(actions.size(), 5);
    QCOMPARE(actions[0]->text(), QStringLiteral("About"));
    QCOMPARE(actions[1]->text(), QStringLiteral("Configuration"));
    QCOMPARE(actions[2]->text(), QStringLiteral("History"));
    QVERIFY(actions[3]->isSeparator());
    QCOMPARE(actions[4]->text(), QStringLiteral("Quit"));

    // Check the visible empty state's exact label and disabled flag here.
    // The private X11 tray regression checks actual desktop clipboard behavior.
    auto* history = actions[2]->menu();
    QVERIFY(history);
    menu->popup(QPoint(0, 0));
    QVERIFY(actions[2]->isVisible() && actions[2]->isEnabled());
    history->popup(QPoint(0, 0));
    const auto recent = history->actions();
    QCOMPARE(recent.size(), 1);
    QCOMPARE(recent[0]->text(), QStringLiteral("No recent results"));
    QVERIFY(recent[0]->isVisible() && !recent[0]->isEnabled());
    history->hide();
    menu->hide();
    QTest::keyClick(display, Qt::Key_Escape);
    QVERIFY(!window.isVisible());

    const auto visibleDialog = []() -> QDialog* {
        for (auto* widget : QApplication::topLevelWidgets()) {
            if (widget->isVisible()) {
                if (auto* dialog = qobject_cast<QDialog*>(widget)) {
                    return dialog;
                }
            }
        }
        return nullptr;
    };
    // Intercept the OS browser handoff; verify no URL is opened until the
    // user activates the link. No external browser or network is needed.
    browserUrl_.clear();
    QDesktopServices::setUrlHandler(QStringLiteral("https"), this, "captureBrowserUrl");
    const auto unsetUrlHandler = qScopeGuard([] {
        QDesktopServices::unsetUrlHandler(QStringLiteral("https"));
    });
    actions[0]->trigger();
    auto* dialog = visibleDialog();
    QVERIFY(dialog);
    QVERIFY(!dialog->testAttribute(Qt::WA_QuitOnClose));
    QCOMPARE(dialog->windowTitle(), QStringLiteral("About Sumshade"));
    auto* label = dialog->findChild<QLabel*>(QStringLiteral("trayInformationText"));
    auto* link = dialog->findChild<QLabel*>(QStringLiteral("repositoryLink"));
    QVERIFY(label && link && link->isVisible());
    const auto version = qEnvironmentVariable("EXPECTED_SUMSHADE_BUILD_VERSION");
    const auto build = version.isEmpty() ? QStringLiteral("Development build")
                                         : QStringLiteral("Version %1").arg(version);
    QCOMPARE(label->text(), QStringLiteral("Sumshade\n%1").arg(build));
    QVERIFY(browserUrl_.isEmpty());
    QVERIFY(QTest::qWaitForWindowExposed(dialog));
    QTest::mouseClick(link, Qt::LeftButton, Qt::NoModifier, link->rect().center());
    QCOMPARE(browserUrl_, QUrl(QStringLiteral("https://github.com/juvinious/sumshade")));
    QVERIFY(dialog->close());
    QVERIFY(!window.isVisible());
}

QTEST_MAIN(CalculatorWindowTest)
#include "calculator_window_test.moc"
