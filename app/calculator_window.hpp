#pragma once

#include <QWidget>

#include "core/calculator.hpp"

class QLineEdit;

class CalculatorWindow final : public QWidget {
public:
    CalculatorWindow();
    void showAtStartup();

protected:
    bool eventFilter(QObject* object, QEvent* event) override;

private:
    void applyKey(calc::Key key);
    void updateDisplay();

    calc::Calculator calculator_;
    QLineEdit* display_;
};
