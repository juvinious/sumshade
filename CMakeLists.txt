cmake_minimum_required(VERSION 3.20)
project(Sumshade VERSION 1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(Qt6 6.2 REQUIRED COMPONENTS Widgets Network)
include(GNUInstallDirs)

# The CMake project version is not a release identifier. Versioned builds
# must explicitly supply their release tag (also works for source archives).
set(SUMSHADE_BUILD_VERSION "" CACHE STRING "Release tag (vX.Y.Z); empty for a development build")
if(NOT SUMSHADE_BUILD_VERSION STREQUAL "" AND
   NOT SUMSHADE_BUILD_VERSION MATCHES "^v[0-9]+\\.[0-9]+\\.[0-9]+$")
    message(FATAL_ERROR "SUMSHADE_BUILD_VERSION must be empty or a release tag of the form vX.Y.Z")
endif()

add_library(calculator_core STATIC core/calculator.cpp)
target_include_directories(calculator_core PUBLIC
    "${CMAKE_CURRENT_SOURCE_DIR}"
    "${CMAKE_CURRENT_SOURCE_DIR}/core"
)

add_library(calculator_session STATIC app/session/session.cpp)
target_link_libraries(calculator_session PUBLIC calculator_core Qt6::Core)

add_library(calculator_widgets STATIC
    app/calculator_window.cpp
    app/presentation/x11_overlay.cpp
    app/tray/tray.cpp
)
target_link_libraries(calculator_widgets PUBLIC calculator_core Qt6::Widgets)
target_compile_definitions(calculator_widgets PRIVATE SUMSHADE_BUILD_VERSION="${SUMSHADE_BUILD_VERSION}")

# XCB is optional: without it the widgets use the frameless fallback.
find_package(PkgConfig QUIET)
if(PkgConfig_FOUND)
    pkg_check_modules(XCB QUIET IMPORTED_TARGET xcb)
    if(TARGET PkgConfig::XCB)
        target_compile_definitions(calculator_widgets PRIVATE SUMSHADE_HAVE_XCB)
        target_link_libraries(calculator_widgets PRIVATE PkgConfig::XCB)
    endif()
endif()

# Single-instance launch: a repeat command shows the running calculator.
add_library(calculator_launch STATIC app/launch/single_instance.cpp)
target_link_libraries(calculator_launch PUBLIC Qt6::Network)

add_executable(sumshade app/main.cpp)
target_link_libraries(sumshade PRIVATE calculator_widgets calculator_session calculator_launch)

# Install layout used for release staging (e.g. --prefix <stage>):
#   bin/sumshade and share/applications/sumshade.desktop.
# packaging/sumshade.desktop is the desktop entry source maintained with the
# release packaging; it is an install input, not generated here.
install(TARGETS sumshade RUNTIME DESTINATION "${CMAKE_INSTALL_BINDIR}")
install(FILES packaging/sumshade.desktop DESTINATION "${CMAKE_INSTALL_DATADIR}/applications")

include(CTest)
if(BUILD_TESTING)
    find_package(Qt6 6.2 REQUIRED COMPONENTS Test)

    add_executable(calculator_core_test tests/core/calculator_test.cpp)
    target_link_libraries(calculator_core_test PRIVATE calculator_core)
    add_test(NAME core.calculator COMMAND calculator_core_test)

    add_executable(calculator_session_test tests/session/session_test.cpp)
    set_target_properties(calculator_session_test PROPERTIES AUTOMOC ON)
    target_link_libraries(calculator_session_test PRIVATE calculator_session Qt6::Test)
    add_test(NAME session.storage COMMAND calculator_session_test)
    set_tests_properties(session.storage PROPERTIES TIMEOUT 30)

    add_executable(calculator_window_test tests/gui/calculator_window_test.cpp)
    set_target_properties(calculator_window_test PROPERTIES AUTOMOC ON)
    target_link_libraries(calculator_window_test PRIVATE calculator_widgets calculator_session Qt6::Test)
    add_test(NAME gui.calculator_window COMMAND calculator_window_test -platform offscreen)
    set_tests_properties(gui.calculator_window PROPERTIES
        TIMEOUT 30
        ENVIRONMENT "EXPECTED_SUMSHADE_BUILD_VERSION=${SUMSHADE_BUILD_VERSION}"
    )
endif()
