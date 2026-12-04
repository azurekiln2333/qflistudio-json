# Keep file referenced by the release build type.
#
# The module contains no Java/Kotlin code and minification is disabled, so this
# file is intentionally empty. It exists because the release build type names it
# explicitly instead of relying on a default path, and so a future enabled
# shrinker fails on an obvious missing-file error rather than silently changing
# the payload.
