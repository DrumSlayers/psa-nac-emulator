# cluster-media/ — what the NAC sends to the instrument cluster for music, and the coding of your car

Two things the other parts use:

- **`erg/`: the coding of your car without the NAC's kernel.** `extract.py` takes the persistence images out of your dump (`erg/images`, made by `setup.sh`, never committed). `iio_shim.so` and `pcl_erg.so` serve them to the factory programs in place of `/proc/oip/ssw/shm_access`. `erg/run.sh CMD…` runs an ARM program with them. A key of the registry that neither these images nor the NAC's persistence daemons can give is answered with the default of its registry line, as the car's own storage holds it: without that, the Drive application read `0xFF` for a parking aid key (`ERG_OVIP_BTEL_DAT_DG_ADAS_GSRV_2_000_1`) and, in the factory screens alone, put its parking view over every page as soon as the ignition was on.
- **The media export chain**: the real `ExportController` and `ExportProtocol` under `qemu-arm`, with the calls of `MediaApp` replayed (`tools/mediaapp.c`) and the frame buffer of the cluster link recorded (`tools/fb2_shim.c`). `nac.py` is the stack, `in_the_car.py` runs it inside the car of the cockpit ("Music to the cluster (without the phone)" in its Android Auto tab), `lvds.py` decodes the objects.

```sh
make erg tools        # done by setup.sh
python3 test.py today # what leaves for an Android Auto track with the factory programs (about a minute)
```

From this folder; `setup.sh` runs `make erg tools` for you.

`test.py` without a word runs `today`, `fix` and `carplay`, about three minutes. `test.py fix`, `test.py carplay` and `make all` need a `52_AA_Cluster_Music` feature in `$NAC_FEATURES`. That feature is not published ([NAC_FEATURES](../README.md#optional-features-nac_features)); without it they do not apply.

`PCL_ERG_LOG=1` in the environment of a program makes `pcl_erg.so` write each read of the coding to its error output.
