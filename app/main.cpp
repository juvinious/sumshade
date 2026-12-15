#include <QApplication>

#include "calculator_window.hpp"

int main(int argc, char* argv[])
{
    QApplication app(argc, argv);
    app.setApplicationName(QStringLiteral("quickcalc"));
    app.setApplicationDisplayName(QStringLiteral("QuickCalc"));
    app.setDesktopFileName(QStringLiteral("quickcalc"));

    CalculatorWindow window;
    window.showAtStartup();
    return app.exec();
}
