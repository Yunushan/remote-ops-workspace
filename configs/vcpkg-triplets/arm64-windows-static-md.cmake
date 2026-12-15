# Same architecture and linkage as the pinned arm64-windows-static-md triplet.
# CPython links the release libraries under lib/, never debug/lib/.
set(VCPKG_TARGET_ARCHITECTURE arm64)
set(VCPKG_CRT_LINKAGE dynamic)
set(VCPKG_LIBRARY_LINKAGE static)
set(VCPKG_BUILD_TYPE release)
