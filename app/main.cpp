#include <QApplication>

#include "calculator_window.hpp"
#include "session/session.hpp"

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("quickcalc"));
    app.setApplicationDisplayName(QStringLiteral("QuickCalc"));
    app.setDesktopFileName(QStringLiteral("quickcalc"));

    quickcalc::Session session;
    (void)session.load(); // Missing or invalid state leaves the calculator at its default.

    CalculatorWindow window(&session.calculator(), [&session](calc::Key key) {
        (void)session.afterKey(key); // A failed write does not undo the key press.
    });
    window.showAtStartup();
    return app.exec();
}
