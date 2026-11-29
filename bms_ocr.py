from difflib import get_close_matches
from rapidocr import RapidOCR

engine = RapidOCR()

BMS_KEYS = [
    # Status -> Battery Status (Module-1)
    *[f"Cell {i}" for i in range(1, 17)],
    "Battery Status", "Pack Voltage (V)", "Pack Current (A)", "SOC (%)", "SOH (%)",
    "Max Chrg Curr Limit (C)", "Cell Balancing Status", "MOSFET Status",
    "Cumulative Charge (Ah)", "Cum Chrg Energy(kWh)", "Cum Discharge (Ah)",
    "Cum Discharge (kwh)", "RTC", "Charge OC Time", "Communication Status",
    "Cycle Count", "Max Cell Voltage (mv)", "Min Cell Voltage (mv)",
    "Cell Delta Voltage (mv)", "Max Cell Temp (°C)", "Min Cell Temp (°C)",
    "Cell Delta Temp (°C)", "Module Internal Temp (°C)", "Mosfet Temp (°C)",
    "Cum Charge Time (hr)", "Cum Discharge Time(hr)", "Software Version",
    "Discharge OC Time", "Alarms Name",

    # Status -> Inverter
    "Battery Charge Voltage", "Charge Current Limit", "Discharge Current Limit",
    "Discharge Voltage", "SOC", "SOH", "System Voltage", "System Total Current",
    "Average Cell Enable", "Full Charge Enable", "Battery Brand",

    # System Config -> Cell Voltage Settings
    "Set Cell Over Voltage L1", "Set Cell Over Voltage L2", "Set Cell Over Voltage L3",
    "Set Cell Over Voltage Hys L1", "Set Cell Over Voltage Hys L2", "Set Cell Over Voltage Hys L3",
    "Set Cell Under Voltage L1", "Set Cell Under Voltage L2", "Set Cell Under Voltage L3",
    "Set Cell Under Voltage Hys L1", "Set Cell Under Voltage Hys L2", "Set Cell Under Voltage Hys L3",
    "Set Cell Voltage Difference L1", "Set Cell Voltage Difference L2", "Set Cell Voltage Difference L3",
    "Set Cell Voltage Difference Thd L1", "Set Cell Voltage Difference Thd L2", "Set Cell Voltage Difference Thd L3",

    # System Config -> Cell Temp Settings
    "Set Cell Over Temperature L1", "Set Cell Over Temperature L2", "Set Cell Over Temperature L3",
    "Set Cell Over Temp Hys L1", "Set Cell Over Temp Hys L2", "Set Cell Over Temp Hys L3",
    "Set Cell Charge Under Temperature L1", "Set Cell Charge Under Temperature L2", "Set Cell Charge Under Temperature L3",
    "Set Cell Under Temp Hys L1", "Set Cell Under Temp Hys L2", "Set Cell Under Temp Hys L3",
    "Set Cell Discharge Over Temperature L1", "Set Cell Discharge Over Temperature L2", "Set Cell Discharge Over Temperature L3",
    "Set Cell Discharge Over Temp Hys L1", "Set Cell Discharge Over Temp Hys L2", "Set Cell Discharge Over Temp Hys L3",
    "Set Cell Discharge Under Temperature L1", "Set Cell Discharge Under Temperature L2", "Set Cell Discharge Under Temperature L3",
    "Set Cell Discharge Under Temp Hys L1", "Set Cell Discharge Under Temp Hys L2", "Set Cell Discharge Under Temp Hys L3",
    "Set Cell Temperature Difference L1", "Set Cell Temperature Difference L2", "Set Cell Temperature Difference L3",
    "Set Cell Temp Difference Thd L1", "Set Cell Temp Difference Thd L2", "Set Cell Temp Difference Thd L3",

    # System Config -> Pack Voltage & Pack Current Settings
    "Set Pack Over Voltage L1", "Set Pack Over Voltage L2", "Set Pack Over Voltage L3",
    "Set Pack Over Voltage Hys L1", "Set Pack Over Voltage Hys L2", "Set Pack Over Voltage Hys L3",
    "Set Pack Under Voltage L1", "Set Pack Under Voltage L2", "Set Pack Under Voltage L3",
    "Set Pack Under Voltage Hys L1", "Set Pack Under Voltage Hys L2", "Set Pack Under Voltage Hys L3",
    "Charge Over Current L1", "Charge Over Current L2", "Charge Over Current L3",
    "Charge Over Current Hys L1", "Charge Over Current Hys L2", "Charge Over Current Hys L3",
    "Discharge Over Current L1", "Discharge Over Current L2", "Discharge Over Current L3",
    "Discharge Over Current Hys L1", "Discharge Over Current Hys L2", "Discharge Over Current Hys L3",

    # System Config -> MOSFET Temp, Capacity & Fault Monitoring
    "Set Mosfet Over Temp L1", "Set Mosfet Over Temp L2", "Set Mosfet Over Temp L3",
    "Set Mosfet Over Temp Hys L1", "Set Mosfet Over Temp Hys L2", "Set Mosfet Over Temp Hys L3",
    "Set Low SOC L1", "Set Low SOC L2", "Set Low SOC L3",
    "Set Low SOC Hys L1", "Set Low SOC Hys L2", "Set Low SOC Hys L3",
    "Set Low SOH L1", "Set Low SOH L2", "Set Low SOH L3",
    "Set Low SOH Hys L1", "Set Low SOH Hys L2", "Set Low SOH Hys L3",
    "Cell Over Voltage Count", "Cell Under Voltage Count", "Overcharge Fault Count",
    "Overdischarge Fault Count", "Cell Under Temp Fault Count", "Cell Over Temp Fault Count",
    "Pack Over Voltage Count", "Pack Under Voltage Count", "Short Circuit Fault Count",

    # Settings -> Charging Control, Balancing, Limiting, System Mgmt, Misc
    "Set Max Charge Current", "Set Current Limit for Cur Limiting", "Set Short Circuit",
    "Set Charge Current Limit", "Set Max Charge V", "Enable ChargeOverCurr",
    "Enable Charge Over Temp", "Enable DisCharge Over Temp", "Enable Internal Over Temp Protection",
    "Enable Charge Under Temp", "Enable Discharge Charge Under Temp", "Enable Internal Under Temp Protection",
    "Set Number of Cell for Balancing", "Module Capacity", "Set Short Circuit Count", "Set Max Ah for Battery CycleCount",
    "Set Cell Voltage Difference", "Set Cell Voltage Difference Hys",
    "Set Current Limiter ON Voltage", "Set Current Limiter Off Voltage Hys", "Set Current Limiter Delay",
    "Set NTC Number of Module", "Set Number of Cell Module", "Sleep Current Threshold",
    "Sleep Mode Time", "Baudrate", "Enable PreCharge", "PreCharge On Delay", "Both MOS Delay",
    "PFC Input Action Enable", "Input PFC Polarity", "Update RTC", "Serial Number", "Part Number",
    "Set Discharge Over Current Count", "SDCard Logg Data Enable", "Perf Log Periodicity",
    "Enable UVL3 Recovery", "Enable Current Limit Mode", "EN BQ Ah for SOC Calculation",
    "Update Current AH for SOC", "InverterType", "Set Module Count", "Enable SOC Based Action",
    "Enable Modbus TTL", "Enable Short Circuit", "Enable Short Circuit Latch", "Enable Cur Limiter Feedback",
]

UNITS = {"mv", "v", "a", "°c", "c", "%", "hr", "ah", "kwh"}
NORM_MAP = {k.lower(): k for k in BMS_KEYS}


def extract_bms_values(image_path):
    res = engine(image_path)
    if not res or not getattr(res, "txts", None):
        return {}

    items = []
    for box, txt in zip(res.boxes, res.txts):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        items.append({
            "txt": txt.strip(),
            "x_min": min(xs),
            "cx": sum(xs) / 4,
            "cy": sum(ys) / 4,
            "h": max(ys) - min(ys),
        })

    extracted = {}
    for item in items:
        low = item["txt"].lower()
        match = get_close_matches(low, NORM_MAP.keys(), n=1, cutoff=0.82)
        if not match:
            continue
        key = NORM_MAP[match[0]]

        row_tol = max(item["h"] * 0.9, 14)
        right_boxes = [
            b for b in items
            if abs(b["cy"] - item["cy"]) <= row_tol
            and b["x_min"] > item["cx"]
            and b["txt"].lower() not in UNITS
            and not get_close_matches(b["txt"].lower(), NORM_MAP.keys(), n=1, cutoff=0.85)
        ]
        right_boxes.sort(key=lambda b: b["x_min"])

        if right_boxes:
            if key.startswith("Cell ") and key[5:].isdigit() and len(right_boxes) >= 2:
                extracted[key] = f"{right_boxes[0]['txt']} | {right_boxes[1]['txt']}"
            else:
                extracted[key] = right_boxes[0]["txt"]

    return extracted