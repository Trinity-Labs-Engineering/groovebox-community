cmake_minimum_required(VERSION 3.22)

project(groovebox_jack VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(PkgConfig REQUIRED)
pkg_check_modules(JACK REQUIRED IMPORTED_TARGET jack)

add_library(groovebox_bridge_core INTERFACE)
target_include_directories(groovebox_bridge_core INTERFACE src)
target_compile_features(groovebox_bridge_core INTERFACE cxx_std_20)

add_executable(groovebox-jack src/main.cpp)
target_link_libraries(groovebox-jack PRIVATE groovebox_bridge_core PkgConfig::JACK)
target_compile_options(groovebox-jack PRIVATE -Wall -Wextra -Wpedantic)

option(GROOVEBOX_JACK_BUILD_TESTS "Build Groovebox JACK bridge tests" ON)
if(GROOVEBOX_JACK_BUILD_TESTS)
    enable_testing()
    add_executable(groovebox_jack_tests tests/BridgeDspTests.cpp)
    target_link_libraries(groovebox_jack_tests PRIVATE groovebox_bridge_core)
    target_compile_options(groovebox_jack_tests PRIVATE -Wall -Wextra -Wpedantic)
    add_test(NAME groovebox_jack_core COMMAND groovebox_jack_tests)
endif()
