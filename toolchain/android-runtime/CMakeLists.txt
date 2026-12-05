cmake_minimum_required(VERSION 3.22)
# Android packages the same self-contained PIE without a writable/private STL.
if(ANDROID)
  set(ANDROID_STL c++_static CACHE STRING "NDK C++ runtime" FORCE)
endif()
project(qfli_json_driver LANGUAGES CXX)

# Configure/build only on GitHub-hosted runners. No vendored/generated cache is
# written into the source tree. Both dependencies are immutable reviewed inputs.
if(NOT "$ENV{GITHUB_ACTIONS}" STREQUAL "true")
  message(FATAL_ERROR "Configure and build this driver in GitHub Actions only")
endif()

include(FetchContent)
set(JSON_BuildTests OFF CACHE BOOL "" FORCE)
set(JSON_Install OFF CACHE BOOL "" FORCE)
FetchContent_Declare(nlohmann_json
  GIT_REPOSITORY https://github.com/nlohmann/json.git
  GIT_TAG 55f93686c01528224f448c19128836e7df245f72
  GIT_SHALLOW FALSE
  GIT_PROGRESS FALSE)
FetchContent_Declare(picosha2
  GIT_REPOSITORY https://github.com/okdshin/PicoSHA2.git
  GIT_TAG 161cb3fc4170fa7a3eca9e582cebd27cc4d1fe29
  GIT_SHALLOW FALSE
  GIT_PROGRESS FALSE)
FetchContent_MakeAvailable(nlohmann_json)
# PicoSHA2 is header-only. Populate it without invoking upstream sample targets.
FetchContent_GetProperties(picosha2)
if(NOT picosha2_POPULATED)
  FetchContent_Populate(picosha2)
endif()

add_executable(qfli_json_driver driver.cc)
# The installed file carries a .so name because jniLibs/<abi>/ is the only
# installable native directory. The installed bytes are the built PIE itself:
# OUTPUT_NAME without the suffix and SUFFIX ".so" name one artifact, so no
# post-build copy or rename can diverge the candidate, gate and release bytes.
set_target_properties(qfli_json_driver PROPERTIES
  OUTPUT_NAME libqfli_toolchain
  SUFFIX ".so"
  CXX_STANDARD 17
  CXX_STANDARD_REQUIRED YES
  CXX_EXTENSIONS NO
  POSITION_INDEPENDENT_CODE YES)
target_include_directories(qfli_json_driver SYSTEM PRIVATE "${picosha2_SOURCE_DIR}")
target_link_libraries(qfli_json_driver PRIVATE nlohmann_json::nlohmann_json)
target_compile_options(qfli_json_driver PRIVATE
  -fPIE -Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion
  -fstack-protector-strong)
target_link_options(qfli_json_driver PRIVATE
  -pie -Wl,-z,relro -Wl,-z,now -Wl,-z,noexecstack
  -Wl,-z,max-page-size=16384)
if(ANDROID)
  if(NOT ANDROID_ABI STREQUAL "arm64-v8a" AND NOT ANDROID_ABI STREQUAL "x86_64")
    message(FATAL_ERROR "JSON driver requires arm64-v8a or x86_64")
  endif()
  # No private NDK/platform crypto library or Flutter/JNI dependency.
  if(NOT ANDROID_STL STREQUAL "c++_static")
    message(FATAL_ERROR "JSON driver requires the static NDK C++ runtime")
  endif()
endif()

# Producer includes these exact upstream notices in the generated package.
file(MAKE_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/notices")
configure_file("${picosha2_SOURCE_DIR}/LICENSE"
  "${CMAKE_CURRENT_BINARY_DIR}/notices/PicoSHA2-LICENSE" COPYONLY)
configure_file("${nlohmann_json_SOURCE_DIR}/LICENSE.MIT"
  "${CMAKE_CURRENT_BINARY_DIR}/notices/nlohmann-json-LICENSE.MIT" COPYONLY)
install(TARGETS qfli_json_driver RUNTIME DESTINATION .)
install(DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}/notices/" DESTINATION notices)
