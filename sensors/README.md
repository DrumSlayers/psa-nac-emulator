# sensors/ — frames of the NAC's sensor pipe

`frame.py` builds the frames the Android Auto service of the NAC reads on its sensor pipe (outside temperature, fuel…). `android-auto/bench.py` uses it for its `fuel` command.

`frame_trial.py BINARY` passes frames to the real ARM reader of `conn_AndroidAutoProjection.out`, executed with Unicorn (`pip install unicorn pyelftools`). Its addresses are those of one binary only, SHA-256 `a9d276efb4e23d63b680bebc998b1aa4aea84f41e57798b1c761599d457d873f` (firmware 44.07.33.32); a binary patched by a mod has another checksum and was not tried. Take the binary from your own dump.
