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

} // namespace

void Calculator::press(Key key) {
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
    pending_ = Operation::None;
    state_ = State::Value;
}

void Calculator::setError() {
    display_ = "Error";
    pending_ = Operation::None;
    state_ = State::Error;
}

} // namespace calc
