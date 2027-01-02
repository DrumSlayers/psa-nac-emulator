# cockpit/ — the window: NAC screen, keys, instrument cluster, CAN bus

From this folder (from the top of the repository: `./nac-emu cockpit …`, `./nac-emu test cockpit`):

```sh
./cockpit.sh                 # window; factory screens of the NAC (20 to 45 s); plugs the virtual phone if it is there
./cockpit.sh --no-hmi        # without starting the factory screens
./cockpit.sh --no-phone      # without plugging the phone (the Android Auto tab does it)
./cockpit.sh --photo f.png   # no window: plays a scenario and saves pictures (--wait S: with the NAC, S seconds)
./cockpit.sh --run DIR       # another run directory than run/ (one window per run directory)
../tools/test.sh cockpit     # tests: frames, relay, plugging with a fake bench, cluster, keys
```

Closing the window, Ctrl-C or SIGTERM stops everything the cockpit started.

![The cockpit window](../docs/img/cockpit.webp)

## What the window shows

- **Instrument cluster** ("CIROCCO cluster", detachable): drawn by this project, fed by the frames of the bus.
- **NAC screen**, 1920x720, with the controls of the dashboard around it: hazard lights, knob, piano keys, touch keys, steering wheel keys. A greyed key says why in its tooltip.
- **Panels**: Bus (frames, signals, recording, manual sending, and "VuC filter": Strict, as the real NAC behaves, or [Permissive](../car/README.md#permissive-mode)), Vehicle, BSI (the car's computers, below), Android Auto (plug and unplug the virtual phone), Logs (and the console of the whole system).

## The Vehicle panel of an electric car

With the powertrain Electric (Coding page below, or `--car electric`, `--car corsa-e`), the Vehicle panel has the instruments of an electric car: gears P, R, N and D, a button B next to them for the stronger recuperation (only in D), the drive modes Normal, Sport and Eco, the charge of the traction battery and the slider "Pedal Emulation". Engine speed, fuel, coolant and oil are gone. What the car then sends was recorded in a real Corsa-e; speed and pedal give the rest:

| Signal | Value |
|---|---|
| `GEAR_POSITION_TO_DISPLAY` (`0x128`) | 0 P, 1 R, 2 N, 3 D, 15 B |
| `CURRENT_VEHICLE_MODE` (`0x268`) | 0 Normal, 1 Sport, 3 Eco |
| `BATTERY_STATUS` (`0x3E0`), `ZEV_RANGE_DISPLAY` (`0x31A`) | charge in per cent, range in km |
| `VEHICLE_DIRECTION` (`0x036`) | 0 at standstill, 1 forwards, 2 backwards |
| `FRONT_ELECTRIC_MOTOR_STATUS` (`0x3E1`) | 0 at standstill, 1 driving, 2 while it recuperates and in reverse: the colour of the wheels on the NAC's energy page |
| `HYBRID_POWER_TRACTION` (`0x1E7`) | power of the motor, from -50 to 100 %. Not read by the NAC; our cluster shows it in the dial of the engine speed. Place and scale of PSA-RE, not confirmed by a recording |
| `TRIP_INSTANT_FUEL_CONSUMPTION` (`0x221`) | 0 above 30 km/h, invalid below |
| `XVV_SPEED_MENU_PRESENCE` (`0x361`) | 1 above 10 km/h |
| `RPM` (`0x0B6`), `AUTONOMY` (`0x221`) | invalid: the car does not tell the NAC the speed of its motor |
| coolant (`0x0F6`) and oil temperature (`0x161`), fuel level (`0x161`) | constant |

**Pedal Emulation** changes the power of the motor, never the speed. At 0, the power is the one that holds the speed: it grows with its square, up to 100 kW at 180 km/h. To the right there is more, up to all the motor gives at this speed; to the left less, and further left recuperation, up to 50 kW. At 120 km/h, half way to the left is where driving turns into recuperation; the slower the car, the nearer to 0 that point is. The button "0" puts the slider back. The curve is invented (`motor_power` in `signals.py`), its order of magnitude that of recorded drives.

**Consumption history**: the bars next to the energy flows are not kept by the NAC but sent by the car, and so they are here (`consumption.py`). Speed and motor power fill them as long as the ignition is on: a new bar every 5, 10 or 30 minutes of real time, the newest on the left, green for the consumption, blue for what recuperation gave back. The buttons + and - of the page ask the car for the other lengths, each with its own history. It starts with invented bars. The average on the left comes after 400 m. Only the motor consumes here, so a bar without any distance is missing.

The panel follows the key `drivetrain` of the car's state, not the Coding page: `bus.set_vehicle(drivetrain="electric")` switches it from anywhere. Today only the choice of the car does (`Bus.choose_car`).

## The BSI panel: the car as the NAC sees it

Six pages over the simulated car of [`../car`](../car/README.md), which sends every frame the NAC receives:

| Page | What it is |
|---|---|
| Climate | the climate: state, keys from the car side, ignoring the NAC's keys, cutting every frame |
| Options | what the car says it has (`0x361`, `0x2E1`): one box per option |
| Settings | the settings the car keeps (`0x260`, `0x220`), the speed presets, the clock. What you change on the NAC's screen arrives here |
| Alerts | alerts, the message on screen (`0x1A1`), tyres, service, the lights of the buttons |
| All | every signal of every frame, with a filter; type a value in the table |
| Coding | which car (brand, model, powertrain: [../docs/CARS.md](../docs/CARS.md)), the coding of the car read from your dump, and values of your own in its place |

A box or a number changed here leaves in the next frame. The pages show what the car holds, so a change made by the NAC shows too.

**Coding** is how to try a configuration your car does not have: an option, an application of the menu. Type a value in the "Override" column (hexadecimal, as many bytes as the key), then "Apply and restart the factory screens": the factory screens restart with it, since the programs read the coding when they start. Empty, the car's value is back. Nothing is written to the dump. The keys and their meaning are those of the NAC's registry; which key does what is for you to find, `TELECODING_FCT` in the filter is a good start.

## Several machines, one car

| | NAC ([`../hmi`](../hmi/README.md)) | Android Auto ([`../android-auto`](../android-auto/README.md)) | Whole system ([`../system`](../system/README.md)) |
|---|---|---|---|
| What it is | the factory interface programs under qemu-arm | the Android Auto service of the NAC alone, without its interface | the whole firmware under qemu-system-arm |
| Start | 20 to 45 s, when the window opens | when the window opens, if the Android emulator runs | button of the Logs tab; side panels after about 4 min 30 s, first page after 6 to 9 min; experimental |
| Touch | the finger follows the mouse | touch or **straight** swipe | the finger follows the mouse |

"Reboot NAC" stops the NAC shown (the factory screens, or the whole system when it is the one on screen) and starts it again; the simulated car keeps running. "Automatic" shows Android Auto when the phone is connected; a piano key brings back the page of the NAC, and "Automatic" or "Android Auto" returns to it. A climate change on one machine shows on the others and on the cluster: there is one car (`bus.py`). One Android Auto bench at a time: the cockpit refuses to plug if another `bench.py` runs. The bench takes `../data/rootfs-mods` unless `NAC_ROOTFS` / `ROOTFS` are set.

## Music to the cluster

Android Auto tab, "Music to the cluster": title, artist, album, cover, "Play the track". It needs the factory screens. The real `ExportController` starts in their car, with `ExportProtocol`; the export calls of `MediaApp` are played, the CAN text "Android Auto" of `AndroidAutoApp` is not. The **nac_unchained 1.6** box restarts both programs as its feature 10 leaves them in `../data/rootfs-mods`. The panel shows the source code read in the frame and the LVDS objects received.

Cluster: code `14` (Android Auto, stock), **cover only**, as seen in the car; code `06` ("USB", with nac_unchained 1.6): title, album, artist and cover, as reported on another 508 ([nac_unchained#50](https://github.com/Omelnyk55/nac_unchained/issues/50)).

## Real, simulated, invented, disabled

- **Real**: the programs and the screen of the NAC, the frames it sends ("NAC" in the Bus panel), the Android Auto service and the phone's application, the map of the cluster in Android Auto mode.
- **Simulated**: the car (`bus.py` + `../car/bsi.py`), the "simulated car" frames at the positions of `can-table.txt` (proven); names, scales and enumerations deduced from PSA-RE; the cluster ("simulated cluster").
- **Invented**: the starting values (speed, fuel, mileage…), the climate rules marked as assumptions in [`../car/README.md`](../car/README.md).
- **Disabled**: door locking; passenger and rear doors (no known signal); keys to the NAC while the factory screens are not ready. Keys in detail: `KEYS.md`.
- **Missing**: LVDS objects of the NACs themselves (only the `ExportController` above sends some), sound. The start bar is an estimate over 5 minutes, until the NAC says "ready".

## Files

`cockpit.py` window · `bus.py` car and routing (the commands of [`../car/README.md`](../car/README.md), plus the toggles `recirc`, `rear_defrost` and `stop_start`) · `signals.py` CAN coding · `consumption.py` consumption history of an electric car · `screens.py` the machines · `front_panel.py` controls · `panels.py` panels · `relay.py` takes the place of `bsi.py` in each NAC · `cirocco.py` cluster (notes: `cirocco-notes.md`; it reads typefaces of the car (`PAULETTEcondensed*` for figures, its thin form for the large speed, `PeugeotRegular*` for words) from `../data/rootfs/usr/lib/fonts` when the dump has it) · `nac_music.py` music · `keys.py` keys · `bench-chain.sh` climate daemon of the bench (`50_AA_Climate`, not published: [NAC_FEATURES](../README.md#optional-features-nac_features)).
Logs and recordings: `run/`.

`can-table.txt` and `usdt-table.txt` list where each signal sits in the CAN frames the NAC exchanges with the car: interface facts read from `SensorFramework` (firmware 44.07.33.32), with signal names from the [PSA-RE](https://github.com/prototux/PSA-RE) project. Another firmware may differ.
