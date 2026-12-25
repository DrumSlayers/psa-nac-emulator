# SPDX-License-Identifier: GPL-3.0-or-later
ZIG := ../tools/zig
CC_ARM := $(ZIG) cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9 -O1 -fno-sanitize=all -Wall -Wextra -s -Wl,-z,lazy

# what would go on the NAC: built from the feature folder, and tested here
NAC_FEATURES ?= ../features
LIB := $(NAC_FEATURES)/52_AA_Cluster_Music
# test only
TEST := build/coding_shim.so build/fb2_shim.so build/mediaapp

tools: $(TEST)

all: $(TEST)
	$(MAKE) -C $(LIB)/src payload

build/coding_shim.so: tools/coding_shim.c | build
	$(CC_ARM) -shared -fPIC -o $@ $<

build/fb2_shim.so: tools/fb2_shim.c | build
	$(CC_ARM) -shared -fPIC -o $@ $< -ldl -lpthread

build/mediaapp: tools/mediaapp.c | build
	$(CC_ARM) -o $@ $< -ldl

build:
	mkdir -p $@

# the car's coding for the factory programs, without the NAC's kernel (used by ../system and ../hmi)
erg: erg/iio_shim.so erg/pcl_erg.so erg/ergread
erg/iio_shim.so: erg/iio_shim.c
	$(CC_ARM) -Wno-unused-parameter -shared -fPIC -o $@ $^ -ldl
erg/pcl_erg.so: erg/pcl_erg.c erg/iio_shim.c
	$(CC_ARM) -Wno-unused-parameter -shared -fPIC -o $@ $^ -ldl -lpthread
erg/ergread erg/pclread: %: %.c
	$(CC_ARM) -o $@ $< -ldl

test: all
	/usr/bin/python3 test.py

clean:
	rm -rf build

.PHONY: tools all test clean erg
