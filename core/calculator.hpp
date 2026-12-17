#ifndef CALC_CALCULATOR_HPP
#define CALC_CALCULATOR_HPP

#include <optional>
#include <string>
#include <vector>

namespace calc {

enum class Key {
    Digit0, Digit1, Digit2, Digit3, Digit4,
    Digit5, Digit6, Digit7, Digit8, Digit9,
    Decimal, Add, Subtract, Multiply, Divide, Equals, Clear, Backspace
};

// A four-function calculator that buffers input until Equals. Multiplication and
// division bind more tightly than addition and subtraction; ties go left to right.
// An operator pressed while awaiting an operand replaces the trailing operator.
// Equals in that state only cancels the trailing operator: it restores the last
// operand for editing if an earlier operator is still pending. Equals never
// repeats operations. Digits and decimal start fresh after evaluation, Backspace
// edits only the active entry, and Clear resets all state, including errors.
// Entries accept up to 15 digits. Continuing from a result uses its unrounded value.
class Calculator {
public:
    enum class State { Value, Entry, AwaitingOperand, Error };
    enum class Operation { None, Add, Subtract, Multiply, Divide };

    struct BufferedOperand {
        std::string text;
        Operation followedBy;
    };

    struct Snapshot {
        State state;
        Operation pending; // Last operator in prefix, or None.
        std::string display;
        long double value; // Exact first operand when pending, exact result in Value.
        // Operands already followed by an operator, in input order. In
        // AwaitingOperand, display repeats the final operand in prefix. In
        // Entry, display contains the active operand not yet in prefix.
        // For legacy snapshots only, an empty prefix with a pending operator
        // represents a single left operand spelled as the formatted value.
        std::vector<BufferedOperand> prefix{};
    };

    struct Completion {
        std::string expression;
        std::string result;
    };

    void press(Key key);
    // Active entry, last operand while awaiting input, result, or "Error".
    const std::string& display() const { return display_; }
    // The full pending input, including any trailing operator, or display()
    // when no operation is pending. Operators are spelled +, -, *, and /.
    std::string calculationDisplay() const;

    Snapshot snapshot() const;
    // An invalid snapshot leaves the calculator unchanged. A successful
    // restore clears any completion instead of replaying it.
    bool restore(const Snapshot& snapshot);
    // Set only by Equals on a successful expression with at least one binary
    // operator. The expression matches calculationDisplay() just before Equals;
    // the result matches display() just after it. Cleared on the next press.
    const std::optional<Completion>& completion() const { return completion_; }
    bool completedCalculation() const { return completion_.has_value(); }

private:
    void beginEntry();
    void appendDigit(char digit);
    void selectOperation(Operation operation);
    void cancelTrailingOperation();
    void evaluate();
    void setError();

    std::string display_ = "0";
    State state_ = State::Value;
    long double value_ = 0;
    std::vector<BufferedOperand> prefix_;
    std::optional<Completion> completion_;
};

} // namespace calc

#endif
