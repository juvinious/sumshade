#pragma once

#include <functional>

#include <QWidget>

#include "core/calculator.hpp"

class QLineEdit;
class QScreen;

class CalculatorWindow final : public QWidget {
public:
    // A supplied calculator must outlive the window.
    explicit CalculatorWindow(calc::Calculator* calculator = nullptr,
                              std::function<void(calc::Key)> afterKey = {});
    void showAtStartup(bool allowOverlay = true);
    void showOrRaise();
    // Escape and backdrop dismissal close the window unless this probe returns true.
    void setHideOnDismiss(std::function<bool()> canHide);

protected:
    bool eventFilter(QObject* object, QEvent* event) override;
    void paintEvent(QPaintEvent* event) override;
    void mousePressEvent(QMouseEvent* event) override;
    void mouseReleaseEvent(QMouseEvent* event) override;

private:
    friend class CalculatorWindowTest;
    void prepareOverlay(const QRect& bounds, QScreen* screen);
    bool isBackdrop(const QMouseEvent& event) const;
    void dismiss();
    void applyKey(calc::Key key);
    void updateDisplay();

    calc::Calculator internalCalculator_;
    calc::Calculator* calculator_;
    std::function<void(calc::Key)> afterKey_;
    std::function<bool()> canHideOnDismiss_;
    QWidget* card_;
    QLineEdit* display_;
    bool overlay_ = false;
    Qt::MouseButtons backdropPresses_;
};
