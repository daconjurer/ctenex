#! /bin/bash

echo "just lint"
just lint diff=1
if [ $? -ne 0 ]; then
    echo "Error: lint failed"
    exit 1
fi
echo "DONE!"

echo "just format"
just format diff=1
if [ $? -ne 0 ]; then
    echo "Error: format failed"
    exit 1
fi
echo "DONE!"

echo "just type-check"
just type-check
if [ $? -ne 0 ]; then
    echo "Error: type-check failed"
    exit 1
fi
echo "DONE!"
