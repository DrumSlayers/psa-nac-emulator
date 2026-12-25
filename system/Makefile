# SPDX-License-Identifier: GPL-3.0-or-later
ZIGCC = ../tools/zig cc -target arm-linux-gnueabihf.2.18 -mcpu=cortex_a9
CFLAGS = -O2 -fno-sanitize=all -Wall -Wextra -Wno-unused-parameter -s -Wl,-z,lazy

all: guest/lib/libgalsw.so guest/lib/libvucshim.so guest/lib/libvlowstub.so guest/bin/vucd guest/bin/touchbridge guest/bin/virgld
guest/lib/lib%.so: src/%.c
	@mkdir -p guest/lib
	$(ZIGCC) $(CFLAGS) -fPIC -shared -o $@ $< -ldl -lpthread
guest/bin/%: src/%.c
	@mkdir -p guest/bin
	$(ZIGCC) $(CFLAGS) -o $@ $<
