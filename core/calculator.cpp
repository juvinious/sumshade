#include "calculator.hpp"

#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>

namespace calc {
namespace {

// Keep entries compact and omit floating-point noise from most results.
constexpr int displayDigits = 15;

std::string formatValue(long double value) {
    if (value == 0) {
        return "0"; // Do not show negative zero.
    }
    std::ostringstream output;
    output.imbue(std::locale::classic());
    output << std::setprecision(displayDigits) << value;
    return output.str();
}

bool validEntry(const std::string& text) {
    if (text.empty() || text.front() == '.' ||
        (text.size() > 1 && text.front() == '0' && text[1] != '.')) {
        return false;
    }
    int digits = 0;
    bool decimal = false;
    for (const char ch : text) {
        if (ch >= '0' && ch <= '9') {
            if (++digits > displayDigits) {
                return false;
            }
        } else if (ch == '.' && !decimal) {
            decimal = true;
        } else {
            return false;
        }
    }
    return true;
}

} // namespace

std::string Calculator::calculationDisplay() const {
    if (pending_ == Operation::None) {
        return display_;
    }

    // While awaiting an operand, display_ already holds the formatted left value.
    const bool hasRightEntry = state_ == State::Entry;
    std::string text = hasRightEntry ? formatValue(value_) : display_;
    switch (pending_) {
    case Operation::None:
        break;
    case Operation::Add:
        text += '+';
        break;
    case Operation::Subtract:
        text += '-';
        break;
    case Operation::Multiply:
        text += '*';
        break;
    case Operation::Divide:
        text += '/';
        break;
    }
    if (hasRightEntry) {
        text += display_;
    }
    return text;
}

Calculator::Snapshot Calculator::snapshot() const {
    return {state_, pending_, display_, value_};
}

bool Calculator::restore(const Snapshot& snapshot) {
    if (!std::isfinite(snapshot.value)) {
        return false;
    }
    switch (snapshot.pending) {
    case Operation::None:
    case Operation::Add:
    case Operation::Subtract:
    case Operation::Multiply:
    case Operation::Divide:
        break;
    default:
        return false;
    }

    switch (snapshot.state) {
    case State::Value:
    case State::AwaitingOperand:
        if ((snapshot.state == State::Value) != (snapshot.pending == Operation::None) ||
            snapshot.display != formatValue(snapshot.value)) {
            return false;
        }
        break;
    case State::Entry:
        if (!validEntry(snapshot.display)) {
            return false;
        }
        break;
    case State::Error:
        if (snapshot.pending != Operation::None || snapshot.display != "Error" ||
            snapshot.value != 0) {
            return false;
        }
        break;
    default:
        return false;
    }

    display_ = snapshot.display;
    state_ = snapshot.state;
    pending_ = snapshot.pending;
    value_ = snapshot.value;
    completedCalculation_ = false;
    return true;
}

void Calculator::press(Key key) {
    completedCalculation_ = false;
    if (key == Key::Clear) {
        *this = Calculator{};
        return;
    }
    if (state_ == State::Error) {
        return;
    }

    switch (key) {
    case Key::Digit0:
    case Key::Digit1:
    case Key::Digit2:
    case Key::Digit3:
    case Key::Digit4:
    case Key::Digit5:
    case Key::Digit6:
    case Key::Digit7:
    case Key::Digit8:
    case Key::Digit9:
        appendDigit(static_cast<char>('0' + static_cast<int>(key) -
                                      static_cast<int>(Key::Digit0)));
        break;
    case Key::Decimal:
        beginEntry();
        if (display_.find('.') == std::string::npos) {
            display_.push_back('.');
        }
        break;
    case Key::Add:
        selectOperation(Operation::Add);
        break;
    case Key::Subtract:
        selectOperation(Operation::Subtract);
        break;
    case Key::Multiply:
        selectOperation(Operation::Multiply);
        break;
    case Key::Divide:
        selectOperation(Operation::Divide);
        break;
    case Key::Equals:
        if (state_ == State::Entry) {
            finishEntry();
        } else if (state_ == State::AwaitingOperand) {
            pending_ = Operation::None;
            state_ = State::Value;
        }
        break;
    case Key::Backspace:
        if (state_ == State::Entry) {
            display_.pop_back();
            if (display_.empty()) {
                display_ = "0";
            }
        }
        break;
    case Key::Clear:
        break; // Handled above, even in the error state.
    }
}

void Calculator::beginEntry() {
    if (state_ != State::Entry) {
        display_ = "0";
        state_ = State::Entry;
    }
}

void Calculator::appendDigit(char digit) {
    beginEntry();
    if (display_ == "0") {
        display_.front() = digit;
    } else {
        const auto digits = display_.size() -
                            (display_.find('.') == std::string::npos ? 0U : 1U);
        if (digits < displayDigits) {
            display_.push_back(digit);
        }
    }
}

void Calculator::selectOperation(Operation operation) {
    if (state_ == State::Entry) {
        finishEntry();
    }
    if (state_ != State::Error) {
        pending_ = operation;
        state_ = State::AwaitingOperand;
    }
}

void Calculator::finishEntry() {
    std::istringstream input(display_);
    input.imbue(std::locale::classic());
    long double operand = 0;
    if (!(input >> operand)) {
        setError();
        return;
    }

    switch (pending_) {
    case Operation::None:
        value_ = operand;
        break;
    case Operation::Add:
        value_ += operand;
        break;
    case Operation::Subtract:
        value_ -= operand;
        break;
    case Operation::Multiply:
        value_ *= operand;
        break;
    case Operation::Divide:
        if (operand == 0) {
            setError();
            return;
        }
        value_ /= operand;
        break;
    }

    if (!std::isfinite(value_)) {
        setError();
        return;
    }
    display_ = formatValue(value_);
    completedCalculation_ = pending_ != Operation::None;
    pending_ = Operation::None;
    state_ = State::Value;
}

void Calculator::setError() {
    display_ = "Error";
    pending_ = Operation::None;
    state_ = State::Error;
    value_ = 0; // There is no usable accumulator in the error state.
}

} // namespace calc
