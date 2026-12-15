#ifndef CALC_CALCULATOR_HPP
#define CALC_CALCULATOR_HPP

#include <string>

namespace calc {

enum class Key {
    Digit0, Digit1, Digit2, Digit3, Digit4,
    Digit5, Digit6, Digit7, Digit8, Digit9,
    Decimal, Add, Subtract, Multiply, Divide, Equals, Clear, Backspace
};

// A four-function calculator that evaluates from left to right. An operator
// pressed before the right-hand entry replaces the pending operator. Equals
// without an entry cancels any pending operator; it does not repeat operations.
// Digits and decimal start a fresh entry after equals. Backspace only edits an
// active entry, and Clear resets all state, including errors. Entries accept
// up to 15 digits. Results are rounded for display, not before the next operation.
class Calculator {
public:
    void press(Key key);
    const std::string& display() const { return display_; }

private:
    enum class State { Value, Entry, AwaitingOperand, Error };
    enum class Operation { None, Add, Subtract, Multiply, Divide };

    void beginEntry();
    void appendDigit(char digit);
    void selectOperation(Operation operation);
    void finishEntry();
    void setError();

    std::string display_ = "0";
    State state_ = State::Value;
    Operation pending_ = Operation::None;
    long double value_ = 0;
};

} // namespace calc

#endif
