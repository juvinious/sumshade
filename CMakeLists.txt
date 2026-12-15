cmake_minimum_required(VERSION 3.20)
project(QuickCalc VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(Qt6 6.2 REQUIRED COMPONENTS Widgets)

add_library(calculator_core STATIC core/calculator.cpp)
target_include_directories(calculator_core PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}"
    "${CMAKE_CURRENT_SOURCE_DIR}/core"
)

add_library(calculator_widgets STATIC app/calculator_window.cpp)
target_link_libraries(calculator_widgets PUBLIC calculator_core Qt6::Widgets)

add_executable(quickcalc app/main.cpp)
target_link_libraries(quickcalc PRIVATE calculator_widgets)

include(CTest)
if(BUILD_TESTING)
    find_package(Qt6 6.2 REQUIRED COMPONENTS Test)

    add_executable(calculator_core_test tests/core/calculator_test.cpp)
    target_link_libraries(calculator_core_test PRIVATE calculator_core)
    add_test(NAME core.calculator COMMAND calculator_core_test)

    add_executable(calculator_window_test tests/gui/calculator_window_test.cpp)
    set_target_properties(calculator_window_test PROPERTIES AUTOMOC ON)
    target_link_libraries(calculator_window_test PRIVATE calculator_widgets Qt6::Test)
    add_test(NAME gui.calculator_window COMMAND calculator_window_test -platform offscreen)
    set_tests_properties(gui.calculator_window PROPERTIES TIMEOUT 30)
endif()
