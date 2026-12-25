"""The 15 signals a compressor sends, in one fixed order, and how they are stored.

Values are kept as whole numbers in steps of 1/10,000 of their unit. The dataset has at most
four decimals, so nothing is lost, and whole numbers add up to exactly the same total in any
order. That is what makes a shuffled replay end in the same state as a clean one.
"""

SCALE = 10_000

ANALOG = {  # name: unit
    "TP2": "bar",
    "TP3": "bar",
    "H1": "bar",
    "DV_pressure": "bar",
    "Reservoirs": "bar",
    "Oil_temperature": "°C",
    "Motor_current": "A",
}
DIGITAL = (  # each is 0 or 1. The spelling is the dataset's.
    "COMP",
    "DV_eletric",
    "Towers",
    "MPG",
    "LPS",
    "Pressure_switch",
    "Oil_level",
    "Caudal_impulses",
)
SIGNALS = (*ANALOG, *DIGITAL)

# How often a compressor sends a reading.
SECONDS_PER_READING = 10
