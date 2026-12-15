#include "calculator_window.hpp"

#include <QApplication>
#include <QCursor>
#include <QGridLayout>
#include <QKeyEvent>
#include <QLineEdit>
#include <QPushButton>
#include <QScreen>
#include <QSizePolicy>
#include <QStyle>
#include <QVariant>
#include <QVBoxLayout>

#include <optional>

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

CalculatorWindow::CalculatorWindow() : display_(new QLineEdit(this))
{
    setObjectName(QStringLiteral("calculator"));
    setAttribute(Qt::WA_StyledBackground);
    setWindowTitle(QStringLiteral("QuickCalc"));

    auto* outer = new QVBoxLayout(this);
    outer->setContentsMargins(14, 14, 14, 14);
    outer->setSpacing(12);
    outer->setSizeConstraint(QLayout::SetFixedSize);

    display_->setObjectName(QStringLiteral("display"));
    display_->setAccessibleName(tr("Calculator display"));
    display_->setReadOnly(true);
    display_->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    display_->setFocusPolicy(Qt::StrongFocus);
    display_->setFixedHeight(64);
    display_->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    display_->setTextMargins(12, 0, 12, 0);
    outer->addWidget(display_);

    auto* keypad = new QGridLayout;
    keypad->setSpacing(cellGap);
    outer->addLayout(keypad);
    for (const auto& spec : buttons) {
        auto* button = new QPushButton(QString::fromUtf8(spec.label), this);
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

void CalculatorWindow::showAtStartup()
{
    ensurePolished();
    layout()->activate();
    adjustSize();
    if (QGuiApplication::platformName() == QStringLiteral("xcb")) {
        auto* screen = QGuiApplication::screenAt(QCursor::pos());
        if (!screen) {
            screen = QGuiApplication::primaryScreen();
        }
        if (screen) {
            const auto centered = QStyle::alignedRect(Qt::LeftToRight, Qt::AlignCenter, size(),
                                                      screen->availableGeometry());
            move(centered.topLeft());
        }
    }
    show();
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
            close();
        } else {
            applyKey(*key);
        }
    }
    return true;
}

void CalculatorWindow::applyKey(Key key)
{
    calculator_.press(key);
    updateDisplay();
}

void CalculatorWindow::updateDisplay()
{
    display_->setText(QString::fromStdString(calculator_.display()));
}
