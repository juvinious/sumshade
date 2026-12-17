#include "calculator.hpp"

#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>
#include <utility>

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

// Entries have already been limited to valid decimal text of at most 15 digits.
long double parseEntry(const std::string& text) {
    std::istringstream input(text);
    input.imbue(std::locale::classic());
    long double operand = 0;
    input >> operand;
    return operand;
}

using Operation = Calculator::Operation;

char operationSymbol(Operation operation) {
    switch (operation) {
    case Operation::Add: return '+';
    case Operation::Subtract: return '-';
    case Operation::Multiply: return '*';
    case Operation::Divide: return '/';
    default: return '\0';
    }
}

bool applyOperation(long double& left, Operation operation, long double right) {
    switch (operation) {
    case Operation::None:
        left = right;
        break;
    case Operation::Add:
        left += right;
        break;
    case Operation::Subtract:
        left -= right;
        break;
    case Operation::Multiply:
        left *= right;
        break;
    case Operation::Divide:
        if (right == 0) {
            return false;
        }
        left /= right;
        break;
    }
    return std::isfinite(left);
}

} // namespace

std::string Calculator::calculationDisplay() const {
    if (prefix_.empty()) {
        return display_;
    }

    std::string text;
    for (const auto& operand : prefix_) {
        text += operand.text;
        text += operationSymbol(operand.followedBy);
    }
    if (state_ == State::Entry) {
        text += display_;
    }
    return text;
}

Calculator::Snapshot Calculator::snapshot() const {
    return {state_, prefix_.empty() ? Operation::None : prefix_.back().followedBy,
            display_, value_, prefix_};
}

bool Calculator::restore(const Snapshot& snapshot) {
    const bool pending = snapshot.pending != Operation::None;
    if (!std::isfinite(snapshot.value) || (pending && !operationSymbol(snapshot.pending))) {
        return false;
    }

    const auto& prefix = snapshot.prefix;
    if (!prefix.empty()) {
        const auto& first = prefix.front().text;
        if (!pending || prefix.back().followedBy != snapshot.pending ||
            (first != formatValue(snapshot.value) &&
             (!validEntry(first) || parseEntry(first) != snapshot.value))) {
            return false;
        }
        for (std::size_t i = 0; i < prefix.size(); ++i) {
            if (!operationSymbol(prefix[i].followedBy) || (i != 0 && !validEntry(prefix[i].text))) {
                return false;
            }
        }
    }

    switch (snapshot.state) {
    case State::Value:
        if (pending || snapshot.display != formatValue(snapshot.value)) {
            return false;
        }
        break;
    case State::AwaitingOperand:
        if (!pending || snapshot.display != (prefix.empty() ? formatValue(snapshot.value)
                                                             : prefix.back().text)) {
            return false;
        }
        break;
    case State::Entry:
        if (!validEntry(snapshot.display)) {
            return false;
        }
        break;
    case State::Error:
        if (pending || snapshot.display != "Error" || snapshot.value != 0) {
            return false;
        }
        break;
    default:
        return false;
    }

    auto restoredPrefix = prefix;
    if (restoredPrefix.empty() && pending) {
        restoredPrefix.push_back({formatValue(snapshot.value), snapshot.pending});
    }
    display_ = snapshot.display;
    state_ = snapshot.state;
    value_ = snapshot.value;
    prefix_ = std::move(restoredPrefix);
    completion_.reset();
    return true;
}

void Calculator::press(Key key) {
    completion_.reset();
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
            evaluate();
        } else if (state_ == State::AwaitingOperand) {
            cancelTrailingOperation();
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
        if (state_ == State::Value) {
            value_ = 0;
        }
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
    if (state_ == State::AwaitingOperand) {
        prefix_.back().followedBy = operation;
        return;
    }
    if (prefix_.empty() && state_ == State::Entry) {
        value_ = parseEntry(display_);
    }
    prefix_.push_back({display_, operation});
    state_ = State::AwaitingOperand;
}

void Calculator::cancelTrailingOperation() {
    prefix_.pop_back();
    if (prefix_.empty()) {
        display_ = formatValue(value_);
        state_ = State::Value;
    } else {
        state_ = State::Entry;
    }
}

void Calculator::evaluate() {
    if (prefix_.empty()) {
        value_ = parseEntry(display_);
        display_ = formatValue(value_);
        state_ = State::Value;
        return;
    }

    // Fold each multiplicative term in input order, then fold the terms into
    // the total in input order. Keep full precision until formatting the result.
    long double total = 0;
    long double term = value_;
    Operation additive = Operation::None;
    for (std::size_t i = 0; i < prefix_.size(); ++i) {
        const auto operation = prefix_[i].followedBy;
        const auto right = parseEntry(i + 1 < prefix_.size() ? prefix_[i + 1].text : display_);
        if (operation == Operation::Multiply || operation == Operation::Divide) {
            if (!applyOperation(term, operation, right)) {
                setError();
                return;
            }
        } else {
            if (!applyOperation(total, additive, term)) {
                setError();
                return;
            }
            additive = operation;
            term = right;
        }
    }
    if (!applyOperation(total, additive, term)) {
        setError();
        return;
    }

    completion_ = Completion{calculationDisplay(), formatValue(total)};
    display_ = completion_->result;
    value_ = total;
    prefix_.clear();
    state_ = State::Value;
}

void Calculator::setError() {
    display_ = "Error";
    prefix_.clear();
    state_ = State::Error;
    value_ = 0;
}

} // namespace calc
