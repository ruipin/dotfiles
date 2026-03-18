#!/bin/bash

# Init
source "$(dirname $(readlink -f $0))/lib_update.bash"
clone "ncurses" --github "mirror/ncurses" --ver "v6.4" $@

# Build
./configure --prefix="$LOCAL_PREFIX" \
  --with-shared \
  --with-normal \
  --without-debug \
  --enable-widec \
  --with-pthread \
  --enable-overwrite
make
make install
