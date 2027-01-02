cmake_minimum_required(VERSION 3.15)
project(crucible_native LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module)

# nanobind is a build-only requirement in the isolated build environment; locate its CMake
# package through the build interpreter instead of relying on a system install location.
execute_process(
  COMMAND "${Python_EXECUTABLE}" -c
          "import nanobind, pathlib; print(pathlib.Path(nanobind.__file__).parent / 'cmake')"
  OUTPUT_VARIABLE NANOBIND_CMAKE_DIR
  OUTPUT_STRIP_TRAILING_WHITESPACE
  RESULT_VARIABLE NANOBIND_LOOKUP
)
if(NOT NANOBIND_LOOKUP EQUAL 0)
  message(FATAL_ERROR "nanobind python package is missing from the build environment")
endif()
list(APPEND CMAKE_PREFIX_PATH "${NANOBIND_CMAKE_DIR}")
find_package(nanobind CONFIG REQUIRED)

nanobind_add_module(crucible_native src/module.cpp)
target_compile_features(crucible_native PRIVATE cxx_std_20)

# Portable standard C++20 only: no SIMD intrinsics, no compiler extensions, no fast-math and no
# FMA contraction. Every compiler gets strict ordinary floating point semantics.
target_compile_options(crucible_native PRIVATE
  $<$<CXX_COMPILER_ID:MSVC>:/std:c++20 /fp:strict /EHsc /W4>
  $<$<NOT:$<CXX_COMPILER_ID:MSVC>>:-fno-fast-math -ffp-contract=off -Wall -Wextra>
)

install(TARGETS crucible_native DESTINATION .)
