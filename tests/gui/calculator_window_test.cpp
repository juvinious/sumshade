#include "app/calculator_window.hpp"

#include <QLineEdit>
#include <QPushButton>
#include <QtTest>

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
    void arithmetic_data();
    void arithmetic();
    void editingAndDismissalWhileButtonFocused();
    void divideByZeroAndRecover();
};

void CalculatorWindowTest::arithmetic_data()
{
    QTest::addColumn<QString>("input");
    QTest::addColumn<QString>("expected");
    QTest::newRow("add-integer") << QStringLiteral("7+8=") << QStringLiteral("15");
    QTest::newRow("add-decimal") << QStringLiteral("0.5+2.25=") << QStringLiteral("2.75");
    QTest::newRow("subtract-integer") << QStringLiteral("9-4=") << QStringLiteral("5");
    QTest::newRow("subtract-decimal") << QStringLiteral("3.5-1.25=") << QStringLiteral("2.25");
    QTest::newRow("multiply-integer") << QStringLiteral("6*7=") << QStringLiteral("42");
    QTest::newRow("multiply-decimal") << QStringLiteral("7.5*0.5=") << QStringLiteral("3.75");
    QTest::newRow("divide-integer") << QStringLiteral("8/2=") << QStringLiteral("4");
    QTest::newRow("divide-decimal") << QStringLiteral("7.5/2.5=") << QStringLiteral("3");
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

    for (auto key : input) {
        auto* button = findButton(window, buttonLabel(key));
        QVERIFY(button);
        QVERIFY(button->isVisible());
        QTest::mouseClick(button, Qt::LeftButton);
    }
    QCOMPARE(display->text(), expected);

    auto* clear = findButton(window, QStringLiteral("AC"));
    QVERIFY(clear);
    QTest::mouseClick(clear, Qt::LeftButton);
    QCOMPARE(display->text(), QStringLiteral("0"));
    QTest::keyClicks(clear, input);
    QCOMPARE(display->text(), expected);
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
    CalculatorWindow window;
    window.showAtStartup();
    QVERIFY(QTest::qWaitForWindowExposed(&window));
    auto* display = window.findChild<QLineEdit*>(QStringLiteral("display"));
    QVERIFY(display);

    QTest::keyClicks(display, QStringLiteral("9/0"));
    QTest::keyClick(display, Qt::Key_Return);
    const auto error = display->text();
    QVERIFY2(error.contains(QStringLiteral("error"), Qt::CaseInsensitive) ||
                 error.contains(QStringLiteral("zero"), Qt::CaseInsensitive),
             qPrintable(error));
    QTest::keyClick(display, Qt::Key_C);
    QCOMPARE(display->text(), QStringLiteral("0"));
    QTest::keyClicks(display, QStringLiteral("1+2"));
    QTest::keyClick(display, Qt::Key_Return);
    QCOMPARE(display->text(), QStringLiteral("3"));
}

QTEST_MAIN(CalculatorWindowTest)
#include "calculator_window_test.moc"
