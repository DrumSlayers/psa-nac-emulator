# SPDX-License-Identifier: GPL-3.0-or-later
"""The consumption history an electric car keeps for the energy page of the NAC.

The NAC stores none of it. The car (its BSI) measures the consumption, closes a bar every few minutes and sends the
six last ones: consumption in 0x39A, recuperated energy in 0x320. The buttons + and - of the page only ask the car
for another length of the bars (0x329). The page follows once the car confirms it, in two bits of 0x320.

Recorded in a Corsa-e (2027-01-01): the newest bar is the first, a new one shifts the others by one place, and the
time runs on while the car stands. That each length has a history of its own was seen in a BSI on a bench. How the
car measures is not known: the arithmetic here, without heating or other consumers, and the first bars are INVENTED.
bus.py feeds this with the speed and the motor power of the Vehicle panel, and puts the result in the car's frames.
"""
import signals

LENGTHS = (5, 10, 30)                       # minutes per bar, in the order of the car's code for them
REQUEST, REQUESTED_LENGTH = 0x329, (4, 2, 2)        # frame of the NAC: byte, bit, number of bits
CONSUMPTION, RECUPERATION = 0x39A, 0x320
BARS = (1, 7, 6), (1, 1, 6), (2, 3, 6), (3, 5, 6), (4, 7, 6), (4, 1, 6)
TRIP_AVERAGE = (6, 2, 9)                    # 0.1 kWh/100 km
LENGTH = (1, 2, 2)                          # the confirmation: CONSUMPTION_HISTORY_PERIOD_DURATION, proposed to PSA-RE
NO_BAR, HIGHEST_BAR, HIGHEST_RECUPERATION = 63, 50, 20      # kWh/100 km, PSA-RE
TRIP_AVERAGE_FROM = 0.4                     # km: below, the recorded car sends 0

# (consumption, recuperation) of each bar, the newest first
FIRST_BARS = (((16, 2), (21, 3), (14, 4), (18, 1), (24, 2), (17, 3)),
              ((18, 2), (16, 3), (20, 2), (15, 3), (19, 1), (22, 2)),
              ((17, 2), (18, 3), (21, 2), (16, 2), (23, 1), (19, 3)))


class Measure:
    """What the car has used since `start()`: for one bar that is not complete yet, or for the trip."""

    def __init__(self):
        self.start()

    def start(self):
        self.seconds = self.km = self.drawn = self.recuperated = 0.0        # the last two in kWh

    def add(self, seconds, speed, power):
        self.seconds += seconds
        self.km += speed * seconds / 3600
        energy = power * seconds / 3600
        if energy < 0:
            self.recuperated -= energy
        else:
            self.drawn += energy

    def consumption(self):
        """kWh/100 km without what came back, within what the car can send."""
        return max(0, min(HIGHEST_BAR, 100 * (self.drawn - self.recuperated) / self.km))

    def bar(self):
        if not self.km:
            return NO_BAR, 0
        return self.consumption(), min(HIGHEST_RECUPERATION, 100 * self.recuperated / self.km)


class ConsumptionHistory:
    def __init__(self):
        self.length = 0                     # index in LENGTHS of the one shown
        self.bars = [list(bars) for bars in FIRST_BARS]
        self.running = [Measure() for _ in LENGTHS]
        self.trip = Measure()

    def drive(self, seconds, speed, power):
        """`seconds` at this speed (km/h) and motor power (kW, negative: recuperation)."""
        self.trip.add(seconds, speed, power)
        for minutes, bars, measure in zip(LENGTHS, self.bars, self.running):
            measure.add(seconds, speed, power)
            if measure.seconds >= 60 * minutes:
                bars.insert(0, measure.bar())
                bars.pop()
                measure.start()

    def request(self, data):
        """Frame REQUEST of the NAC."""
        wanted = signals.get(data, *REQUESTED_LENGTH)
        if wanted is not None and wanted < len(LENGTHS):
            self.length = wanted

    def fields(self):
        """As signals.electric_fields()."""
        average = 0
        if self.trip.km >= TRIP_AVERAGE_FROM:
            average = round(10 * self.trip.consumption())
        bars = self.bars[self.length]
        return {
            CONSUMPTION: (*((*place, round(used)) for place, (used, _) in zip(BARS, bars)), (*TRIP_AVERAGE, average)),
            RECUPERATION: (*((byte, 7, 5, round(back)) for byte, (_, back) in enumerate(bars, 1)),
                           (*LENGTH, self.length)),
        }
