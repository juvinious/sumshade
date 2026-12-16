#!/bin/bash
if [[ "$1" == "rebuild" ]]; then
    rm -fr build
fi
cmake -S . -B build -DBUILD_TESTING=OFF
cmake --build build
cp ./build/sumshade .
echo "Run ./sumshade"
