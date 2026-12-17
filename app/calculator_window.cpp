#include "calculator_window.hpp"
#include "presentation/x11_overlay.hpp"

#include <QApplication>
#include <QCursor>
#include <QGridLayout>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QMouseEvent>
#include <QPainter>
#include <QPushButton>
#include <QScreen>
#include <QSizePolicy>
#include <QStyle>
#include <QSurfaceFormat>
#include <QVariant>
#include <QVBoxLayout>
#include <QWindow>

#include <limits>
#include <optional>
#include <utility>

namespace {

using calc::Key;

constexpr int cellWidth = 64;
constexpr int cellHeight = 46;
constexpr int cellGap = 8;

struct ButtonSpec {
    Key key;
    const char* label;
    const char* kind;
    int row;
    int column;
    int rows = 1;
    int columns = 1;
    const char* accessibleName = nullptr;
};

constexpr ButtonSpec buttons[] = {
    {Key::Clear, "AC", "utility", 0, 0, 1, 1, "Clear"},
    {Key::Backspace, "⌫", "utility", 0, 1, 1, 1, "Backspace"},
    {Key::Divide, "÷", "operator", 0, 2, 1, 1, "Divide"},
    {Key::Multiply, "×", "operator", 0, 3, 1, 1, "Multiply"},
    {Key::Digit7, "7", "digit", 1, 0},
    {Key::Digit8, "8", "digit", 1, 1},
    {Key::Digit9, "9", "digit", 1, 2},
    {Key::Subtract, "−", "operator", 1, 3, 1, 1, "Subtract"},
    {Key::Digit4, "4", "digit", 2, 0},
    {Key::Digit5, "5", "digit", 2, 1},
    {Key::Digit6, "6", "digit", 2, 2},
    {Key::Add, "+", "operator", 2, 3, 1, 1, "Add"},
    {Key::Digit1, "1", "digit", 3, 0},
    {Key::Digit2, "2", "digit", 3, 1},
    {Key::Digit3, "3", "digit", 3, 2},
    {Key::Equals, "=", "equals", 3, 3, 2, 1, "Equals"},
    {Key::Digit0, "0", "digit", 4, 0, 1, 2},
    {Key::Decimal, ".", "digit", 4, 2, 1, 1, "Decimal point"},
};

constexpr auto calculatorStyleSheet = R"(
    QWidget#calculator { background: #22232d; }
    QLabel#cardTitle { color: #e9dcff; font-weight: 600; }
    QLineEdit#display {
        background: #151620;
        color: #faf8ff;
        selection-background-color: #685297;
        selection-color: #ffffff;
        border: 1px solid #404153;
        border-radius: 9px;
        font-size: 22px;
        font-weight: 600;
    }
    QLineEdit#display:focus { border-color: #b9a2fb; }
    QPushButton {
        background: #333441;
        color: #f6f4fc;
        border: 2px solid transparent;
        border-radius: 8px;
        font-size: 18px;
        font-weight: 600;
    }
    QPushButton[kind="utility"] { background: #453547; color: #ffe1ee; }
    QPushButton[kind="operator"] { background: #40365b; color: #e9dcff; }
    QPushButton:hover { background: #4e5063; }
    QPushButton:pressed { background: #63657d; }
    QPushButton:focus { border-color: #b9a2fb; }
    QPushButton[kind="equals"] { background: #f7ae65; color: #241a13; }
    QPushButton[kind="equals"]:hover { background: #ffc58e; }
    QPushButton[kind="equals"]:pressed { background: #e59b56; }
    QPushButton[kind="equals"]:focus { border-color: #fff0dc; }
)";

std::optional<Key> translatedKey(const QKeyEvent& event)
{
    constexpr Key digits[] = {Key::Digit0, Key::Digit1, Key::Digit2, Key::Digit3, Key::Digit4,
                              Key::Digit5, Key::Digit6, Key::Digit7, Key::Digit8, Key::Digit9};
    if (event.key() >= Qt::Key_0 && event.key() <= Qt::Key_9) {
        return digits[event.key() - Qt::Key_0];
    }

    switch (event.key()) {
    case Qt::Key_Period:
        return Key::Decimal;
    case Qt::Key_Comma:
        // Some keyboard layouts put a comma on the numeric keypad's decimal key.
        if (event.modifiers().testFlag(Qt::KeypadModifier)) {
            return Key::Decimal;
        }
        return std::nullopt;
    case Qt::Key_Plus:
        return Key::Add;
    case Qt::Key_Minus:
        return Key::Subtract;
    case Qt::Key_Asterisk:
        return Key::Multiply;
    case Qt::Key_Slash:
        return Key::Divide;
    case Qt::Key_Equal:
    case Qt::Key_Return:
    case Qt::Key_Enter:
        return Key::Equals;
    case Qt::Key_C:
    case Qt::Key_Clear:
    case Qt::Key_Delete:
        return Key::Clear;
    case Qt::Key_Backspace:
        return Key::Backspace;
    default:
        return std::nullopt;
    }
}

}  // namespace

CalculatorWindow::CalculatorWindow(calc::Calculator* calculator,
                                   std::function<void(calc::Key)> afterKey)
    : QWidget(nullptr, Qt::Window | Qt::FramelessWindowHint),
      calculator_(calculator ? calculator : &internalCalculator_),
      afterKey_(std::move(afterKey)),
      card_(new QWidget(this)),
      display_(new QLineEdit(card_))
{
    setWindowTitle(QStringLiteral("Sumshade"));

    // One managed window: the calculator is opaque and the area outside it
    // is the backdrop. Neither part can outlive or stack apart from the other.
    card_->setObjectName(QStringLiteral("calculator"));
    card_->setAttribute(Qt::WA_StyledBackground);
    auto* frame = new QVBoxLayout(this);
    frame->setContentsMargins(0, 0, 0, 0);
    frame->addWidget(card_, 0, Qt::AlignCenter);

    auto* outer = new QVBoxLayout(card_);
    outer->setContentsMargins(14, 14, 14, 14);
    outer->setSpacing(0);
    outer->setSizeConstraint(QLayout::SetFixedSize);

    auto* title = new QLabel(windowTitle(), card_);
    title->setObjectName(QStringLiteral("cardTitle"));
    title->setMinimumHeight(24);  // Keep the display and keypad at their original positions.
    outer->addWidget(title);
    outer->addSpacing(4);

    display_->setObjectName(QStringLiteral("display"));
    display_->setAccessibleName(tr("Calculator display"));
    display_->setReadOnly(true);
    // The calculator owns the text; don't trim it to QLineEdit's default limit.
    display_->setMaxLength(std::numeric_limits<int>::max());
    display_->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    display_->setFocusPolicy(Qt::StrongFocus);
    display_->setFixedHeight(64);
    display_->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    display_->setTextMargins(12, 0, 12, 0);
    outer->addWidget(display_);

    outer->addSpacing(12);
    auto* keypad = new QGridLayout;
    keypad->setSpacing(cellGap);
    outer->addLayout(keypad);
    for (const auto& spec : buttons) {
        auto* button = new QPushButton(QString::fromUtf8(spec.label), card_);
        button->setProperty("kind", QString::fromLatin1(spec.kind));
        if (spec.accessibleName) {
            button->setAccessibleName(QString::fromLatin1(spec.accessibleName));
        }
        button->setFixedSize(spec.columns * (cellWidth + cellGap) - cellGap,
                             spec.rows * (cellHeight + cellGap) - cellGap);
        button->setFocusPolicy(Qt::StrongFocus);
        keypad->addWidget(button, spec.row, spec.column, spec.rows, spec.columns);
        connect(button, &QPushButton::clicked, this, [this, key = spec.key] { applyKey(key); });
    }

    setStyleSheet(QString::fromLatin1(calculatorStyleSheet));
    updateDisplay();
    display_->setFocus();
    qApp->installEventFilter(this);
}

void CalculatorWindow::showAtStartup(bool allowOverlay)
{
    if (isVisible()) {
        return;
    }
    ensurePolished();
    card_->layout()->activate();
    const auto cardSize = card_->size();

    QScreen* screen = nullptr;
    if (QGuiApplication::platformName() == QStringLiteral("xcb")) {
        screen = QGuiApplication::screenAt(QCursor::pos());
        if (!screen) {
            screen = QGuiApplication::primaryScreen();
        }
    }
    backdropPresses_ = {};
    if (screen && allowOverlay && presentation::canCheckX11Overlay()) {
        const auto bounds = screen->geometry();
        if (bounds.width() >= cardSize.width() && bounds.height() >= cardSize.height()) {
            prepareOverlay(bounds, screen);
            // Check the unmapped window: never show a screen-sized opaque substitute.
            create();
            const auto* surface = windowHandle();
            if (surface && surface->format().alphaBufferSize() > 0 &&
                presentation::hasX11Compositing(internalWinId())) {
                show();
                return;
            }
        }
    }

    if (overlay_) {
        destroy();
        overlay_ = false;
        setWindowFlag(Qt::WindowStaysOnTopHint, false);
        setAttribute(Qt::WA_TranslucentBackground, false);
        setAttribute(Qt::WA_NoSystemBackground, false);
    }
    setFixedSize(cardSize);
    if (screen) {
        if (const auto* surface = windowHandle(); !surface || surface->screen() != screen) {
            setScreen(screen);
        }
        const auto centered = QStyle::alignedRect(Qt::LeftToRight, Qt::AlignCenter, size(),
                                                  screen->availableGeometry());
        move(centered.topLeft());
    }
    // In particular, do not ask for global placement or clicks on native Wayland.
    show();
}

void CalculatorWindow::showOrRaise()
{
    // Recheck the screen and compositor when reopening a hidden window.
    showAtStartup();
    if (isMinimized()) {
        setWindowState(windowState() & ~Qt::WindowMinimized);
    }
    raise();
    activateWindow();
}

void CalculatorWindow::setHideOnDismiss(std::function<bool()> canHide)
{
    canHideOnDismiss_ = std::move(canHide);
}

void CalculatorWindow::dismiss()
{
    if (canHideOnDismiss_ && canHideOnDismiss_()) {
        hide();
    } else {
        close();
    }
}

void CalculatorWindow::prepareOverlay(const QRect& bounds, QScreen* screen)
{
    // A native window's alpha visual must be chosen before it is created.
    if (!overlay_) {
        destroy();
        overlay_ = true;
        setAttribute(Qt::WA_TranslucentBackground);
        setWindowFlag(Qt::WindowStaysOnTopHint);
        setMinimumSize(0, 0);
        setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX);
    }
    if (const auto* surface = windowHandle(); screen && (!surface || surface->screen() != screen)) {
        setScreen(screen);
    }
    setGeometry(bounds);
}

void CalculatorWindow::paintEvent(QPaintEvent* event)
{
    if (!overlay_) {
        QWidget::paintEvent(event);
        return;
    }
    QPainter painter(this);
    painter.setCompositionMode(QPainter::CompositionMode_Source);
    painter.fillRect(rect(), QColor(0, 0, 0, 150));
}

bool CalculatorWindow::isBackdrop(const QMouseEvent& event) const
{
    return overlay_ && !card_->geometry().contains(event.position().toPoint());
}

void CalculatorWindow::mousePressEvent(QMouseEvent* event)
{
    const bool onBackdrop = isBackdrop(*event);
    backdropPresses_.setFlag(event->button(), onBackdrop);
    if (onBackdrop) {
        event->accept();
        return;
    }
    QWidget::mousePressEvent(event);
}

void CalculatorWindow::mouseReleaseEvent(QMouseEvent* event)
{
    const bool beganOnBackdrop = backdropPresses_.testFlag(event->button());
    backdropPresses_.setFlag(event->button(), false);
    const bool onBackdrop = isBackdrop(*event);
    if (beganOnBackdrop || onBackdrop) {
        event->accept();
        // Keep the window in place for the complete click, without replaying it.
        if (beganOnBackdrop && onBackdrop) {
            dismiss();
        }
        return;
    }
    QWidget::mouseReleaseEvent(event);
}

bool CalculatorWindow::eventFilter(QObject* object, QEvent* event)
{
    // Filter before any focused child can consume Return, Backspace, or Escape.
    if (event->type() != QEvent::KeyPress && event->type() != QEvent::ShortcutOverride) {
        return false;
    }
    const auto* target = qobject_cast<QWidget*>(object);
    if (!target || target->window() != this) {
        return false;
    }

    const auto& keyEvent = *static_cast<QKeyEvent*>(event);
    if (keyEvent.modifiers() & (Qt::ControlModifier | Qt::AltModifier | Qt::MetaModifier)) {
        return false;  // Leave shortcuts such as Ctrl+C to the focused widget.
    }
    const bool escape = keyEvent.key() == Qt::Key_Escape;
    const auto key = translatedKey(keyEvent);
    if (!escape && !key) {
        return false;
    }

    event->accept();
    if (event->type() == QEvent::KeyPress) {
        if (escape) {
            dismiss();
        } else {
            applyKey(*key);
        }
    }
    return true;
}

void CalculatorWindow::applyKey(Key key)
{
    calculator_->press(key);
    updateDisplay();
    if (afterKey_) {
        afterKey_(key);
    }
}

void CalculatorWindow::updateDisplay()
{
    // The read-only field scrolls to the caret. Return it to the end on
    // calculator input, even if the user moved it to select or copy text.
    display_->setText(QString::fromStdString(calculator_->calculationDisplay()));
    display_->end(false);
}
