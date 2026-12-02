"""MCU knowledge base: pin alternate functions, power pins, emulator mapping.
Extend by adding entries (or load vendor data: STM32 Open Pin Data XML,
Espressif / Nordic pin tables) — the rest of the system is data-driven."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from hardforge.core.model import Component


@dataclass
class McuInfo:
    family: str
    match: tuple[str, ...]
    core: str
    power_pins: tuple[str, ...]
    ground_pins: tuple[str, ...]
    alt: dict[str, list[str]] = field(default_factory=dict)  # pin -> [functions]
    renode_platform: str = ""
    qemu_machine: str = ""
    wokwi_board: str = ""
    flash_kb: int = 0
    ram_kb: int = 0
    gpio_matrix: bool = False      # peripheral signals routable to any GPIO (ESP32 family)

    def functions(self, pin: str) -> list[str]:
        if pin in self.alt:
            return self.alt[pin]
        base = pin.split("/")[0].split("-")[0]
        return self.alt.get(base, [])


STM32F103 = McuInfo(
    family="STM32F1", match=("STM32F103",), core="cortex-m3",
    power_pins=("VDD", "VDD_1", "VDD_2", "VDD_3", "VDDA", "VBAT"),
    ground_pins=("VSS", "VSS_1", "VSS_2", "VSS_3", "VSSA"),
    alt={
        "PA0": ["GPIO", "ADC1_IN0", "USART2_CTS", "TIM2_CH1"],
        "PA1": ["GPIO", "ADC1_IN1", "USART2_RTS", "TIM2_CH2"],
        "PA2": ["GPIO", "ADC1_IN2", "USART2_TX", "TIM2_CH3"],
        "PA3": ["GPIO", "ADC1_IN3", "USART2_RX", "TIM2_CH4"],
        "PA4": ["GPIO", "ADC1_IN4", "SPI1_NSS", "DAC"],
        "PA5": ["GPIO", "ADC1_IN5", "SPI1_SCK"],
        "PA6": ["GPIO", "ADC1_IN6", "SPI1_MISO", "TIM3_CH1"],
        "PA7": ["GPIO", "ADC1_IN7", "SPI1_MOSI", "TIM3_CH2"],
        "PA8": ["GPIO", "TIM1_CH1", "MCO"],
        "PA9": ["GPIO", "USART1_TX", "TIM1_CH2"],
        "PA10": ["GPIO", "USART1_RX", "TIM1_CH3"],
        "PA11": ["GPIO", "USB_DM", "CAN_RX"],
        "PA12": ["GPIO", "USB_DP", "CAN_TX"],
        "PA13": ["SWDIO"], "PA14": ["SWCLK"],
        "PA15": ["GPIO", "JTDI", "SPI1_NSS"],
        "PB0": ["GPIO", "ADC1_IN8", "TIM3_CH3"], "PB1": ["GPIO", "ADC1_IN9", "TIM3_CH4"],
        "PB3": ["GPIO", "JTDO", "SPI1_SCK"], "PB4": ["GPIO", "NJTRST", "SPI1_MISO"],
        "PB5": ["GPIO", "SPI1_MOSI", "I2C1_SMBA"],
        "PB6": ["GPIO", "I2C1_SCL", "TIM4_CH1", "USART1_TX"],
        "PB7": ["GPIO", "I2C1_SDA", "TIM4_CH2", "USART1_RX"],
        "PB8": ["GPIO", "I2C1_SCL", "TIM4_CH3", "CAN_RX"],
        "PB9": ["GPIO", "I2C1_SDA", "TIM4_CH4", "CAN_TX"],
        "PB10": ["GPIO", "I2C2_SCL", "USART3_TX"], "PB11": ["GPIO", "I2C2_SDA", "USART3_RX"],
        "PB12": ["GPIO", "SPI2_NSS"], "PB13": ["GPIO", "SPI2_SCK"],
        "PB14": ["GPIO", "SPI2_MISO"], "PB15": ["GPIO", "SPI2_MOSI"],
        "PC13": ["GPIO", "TAMPER_RTC"], "PC14": ["GPIO", "OSC32_IN"], "PC15": ["GPIO", "OSC32_OUT"],
        "PD0": ["OSC_IN"], "PD1": ["OSC_OUT"],
    },
    renode_platform="platforms/cpus/stm32f103.repl",
    qemu_machine="stm32vldiscovery", wokwi_board="board-stm32-bluepill",
    flash_kb=64, ram_kb=20,
)

_S3_GPIO = [*range(0, 22), *range(35, 49)]      # GPIOs brought out on ESP32-S3-WROOM-1
ESP32S3 = McuInfo(
    family="ESP32-S3", match=("ESP32-S3",), core="xtensa-lx7",
    power_pins=("3V3",), ground_pins=("GND",),
    alt={**{f"IO{n}": ["GPIO", "I2C", "UART", "SPI", "PWM", "TWAI"] for n in _S3_GPIO},
         "RXD0": ["GPIO", "UART0_RX"], "TXD0": ["GPIO", "UART0_TX"],
         "USB_D-": ["GPIO", "USB_DN"], "USB_D+": ["GPIO", "USB_DP"]},
    flash_kb=8192, ram_kb=512, gpio_matrix=True,
)

ESP32 = McuInfo(
    family="ESP32", match=("ESP32-WROOM", "ESP32-S3", "ESP32-C3", "ESP32"),
    core="xtensa-lx6", power_pins=("3V3", "VDD", "VDD3P3"), ground_pins=("GND",),
    alt={f"IO{n}": ["GPIO", "I2C", "UART", "SPI", "PWM"] for n in range(0, 40)},
    wokwi_board="board-esp32-devkit-c-v4", flash_kb=4096, ram_kb=520, gpio_matrix=True,
)

# nRF52840 (bare chip or the Raytac MDBT50Q module): every digital peripheral (TWIM/I2C, UARTE, SPIM, PWM) can be
# routed to any GPIO through PSEL. AIN0–7 on P0.02–P0.05 and P0.28–P0.31. P0.00/P0.01 take the optional 32.768 kHz
# crystal, P0.09/P0.10 are NFC1/NFC2 (GPIO only after UICR NFCPINS is cleared), P0.18 is nRESET when
# CONFIG_GPIO_AS_PINRESET is set. USB D+/D- are dedicated pins.
_NRF_AIN = {2: 0, 3: 1, 4: 2, 5: 3, 28: 4, 29: 5, 30: 6, 31: 7}
NRF52840 = McuInfo(
    family="nRF52", match=("NRF52840", "NRF52832", "MDBT50Q"), core="cortex-m4f",
    power_pins=("VDD", "VDDH"), ground_pins=("VSS", "GND"),
    alt={**{f"P0.{n:02d}": ["GPIO", "I2C", "UART", "SPI", "PWM"] + ([f"AIN{_NRF_AIN[n]}"] if n in _NRF_AIN else [])
            for n in range(32)},
         **{f"P1.{n:02d}": ["GPIO", "I2C", "UART", "SPI", "PWM"] for n in range(16)},
         "D+": ["USB_DP"], "D-": ["USB_DM"], "SWDIO": ["SWDIO"], "SWDCLK": ["SWCLK"]},
    renode_platform="platforms/cpus/nrf52840.repl", flash_kb=1024, ram_kb=256, gpio_matrix=True,
)

# STM32G431 (UFQFPN48; the LQFP32 KB part uses a subset of these pins). PB8 is BOOT0 (pulled down in the
# block): it is left out of FDCAN1_RX/I2C1_SCL so a transceiver's recessive-high RXD can never boot the part into
# the system bootloader. FDCAN1 is therefore on PA11/PA12 (shared with USB: one or the other). PG10 is NRST.
STM32G431 = McuInfo(
    family="STM32G4", match=("STM32G431",), core="cortex-m4f",
    power_pins=("VDD", "VDDA", "VBAT", "VREF+"), ground_pins=("VSS",),
    alt={
        "PA0": ["GPIO", "ADC12_IN1", "TIM2_CH1"], "PA1": ["GPIO", "ADC12_IN2", "OPAMP1_VINP"],
        "PA2": ["GPIO", "ADC1_IN3", "USART2_TX", "LPUART1_TX"], "PA3": ["GPIO", "ADC1_IN4", "USART2_RX", "LPUART1_RX"],
        "PA4": ["GPIO", "ADC2_IN17", "SPI1_NSS", "DAC1_OUT1"], "PA5": ["GPIO", "ADC2_IN13", "SPI1_SCK", "DAC1_OUT2"],
        "PA6": ["GPIO", "ADC2_IN3", "SPI1_MISO", "TIM3_CH1"], "PA7": ["GPIO", "ADC2_IN4", "SPI1_MOSI", "TIM3_CH2"],
        "PA8": ["GPIO", "I2C2_SDA", "TIM1_CH1"], "PA9": ["GPIO", "USART1_TX", "I2C2_SCL", "TIM1_CH2"],
        "PA10": ["GPIO", "USART1_RX", "TIM1_CH3"],
        "PA11": ["GPIO", "USB_DM", "FDCAN1_RX"], "PA12": ["GPIO", "USB_DP", "FDCAN1_TX"],
        "PA13": ["SWDIO"], "PA14": ["SWCLK"], "PA15": ["GPIO", "I2C1_SCL", "USART2_RX", "SPI3_NSS", "TIM2_CH1"],
        "PB0": ["GPIO", "ADC1_IN15", "TIM3_CH3"], "PB1": ["GPIO", "ADC1_IN12", "TIM3_CH4"],
        "PB2": ["GPIO", "ADC2_IN12"], "PB3": ["GPIO", "SWO", "SPI1_SCK", "USART2_TX"],
        "PB4": ["GPIO", "SPI1_MISO", "USART2_RX"], "PB5": ["GPIO", "SPI1_MOSI", "I2C3_SDA"],
        "PB6": ["GPIO", "USART1_TX", "TIM4_CH1"], "PB7": ["GPIO", "USART1_RX", "I2C1_SDA", "TIM4_CH2"],
        "PB9": ["GPIO", "FDCAN1_TX", "I2C1_SDA", "TIM4_CH4"],
        "PB10": ["GPIO", "USART3_TX", "TIM2_CH3"], "PB11": ["GPIO", "USART3_RX", "TIM2_CH4"],
        "PB12": ["GPIO", "SPI2_NSS", "ADC1_IN11"], "PB13": ["GPIO", "SPI2_SCK"],
        "PB14": ["GPIO", "SPI2_MISO", "ADC1_IN5"], "PB15": ["GPIO", "SPI2_MOSI", "ADC2_IN15"],
        "PC4": ["GPIO", "USART1_TX", "I2C2_SCL", "ADC2_IN5"], "PC6": ["GPIO", "TIM3_CH1", "TIM8_CH1"],
        "PC10": ["GPIO", "USART3_TX", "SPI3_SCK"], "PC11": ["GPIO", "USART3_RX", "SPI3_MISO"],
        "PC13": ["GPIO"], "PC14": ["GPIO", "OSC32_IN"], "PC15": ["GPIO", "OSC32_OUT"],
        "PF0": ["GPIO", "OSC_IN", "I2C2_SDA"], "PF1": ["GPIO", "OSC_OUT"],
    },
    renode_platform="platforms/cpus/stm32g4.repl", flash_kb=128, ram_kb=32,
)

# STM32L433 (LQFP48), alternate functions after DS11449 (table "Alternate function AF0 to AF7/AF8 to AF15"); the
# common peripherals only. PH3 is BOOT0 (pulled down in the block); PH0/PH1 the HSE, PC14/PC15 the LSE.
STM32L433 = McuInfo(
    family="STM32L4", match=("STM32L433",), core="cortex-m4f",
    power_pins=("VDD", "VDDA", "VDDUSB", "VBAT"), ground_pins=("VSS", "VSSA"),
    alt={
        "PA0": ["GPIO", "ADC1_IN5", "USART2_CTS", "TIM2_CH1"], "PA1": ["GPIO", "ADC1_IN6", "USART2_RTS", "TIM2_CH2"],
        "PA2": ["GPIO", "ADC1_IN7", "USART2_TX", "LPUART1_TX", "TIM2_CH3"],
        "PA3": ["GPIO", "ADC1_IN8", "USART2_RX", "LPUART1_RX", "TIM2_CH4"],
        "PA4": ["GPIO", "ADC1_IN9", "SPI1_NSS", "SPI3_NSS", "DAC1_OUT1"],
        "PA5": ["GPIO", "ADC1_IN10", "SPI1_SCK", "DAC1_OUT2", "TIM2_CH1"],
        "PA6": ["GPIO", "ADC1_IN11", "SPI1_MISO", "TIM16_CH1"], "PA7": ["GPIO", "ADC1_IN12", "SPI1_MOSI", "I2C3_SCL"],
        "PA8": ["GPIO", "TIM1_CH1", "USART1_CK"], "PA9": ["GPIO", "USART1_TX", "I2C1_SCL", "TIM1_CH2"],
        "PA10": ["GPIO", "USART1_RX", "I2C1_SDA", "TIM1_CH3"],
        "PA11": ["GPIO", "USB_DM", "CAN1_RX", "USART1_CTS"], "PA12": ["GPIO", "USB_DP", "CAN1_TX", "USART1_RTS"],
        "PA13": ["SWDIO"], "PA14": ["SWCLK"], "PA15": ["GPIO", "SPI1_NSS", "SPI3_NSS", "USART2_RX", "TIM2_CH1"],
        "PB0": ["GPIO", "ADC1_IN15", "SPI1_NSS", "TIM1_CH2N"], "PB1": ["GPIO", "ADC1_IN16", "TIM1_CH3N"],
        "PB2": ["GPIO", "LPTIM1_OUT"], "PB3": ["GPIO", "SWO", "SPI1_SCK", "SPI3_SCK", "USART1_RTS", "TIM2_CH2"],
        "PB4": ["GPIO", "SPI1_MISO", "SPI3_MISO", "USART1_CTS", "I2C3_SDA"],
        "PB5": ["GPIO", "SPI1_MOSI", "SPI3_MOSI", "LPTIM1_IN1"],
        "PB6": ["GPIO", "USART1_TX", "I2C1_SCL"], "PB7": ["GPIO", "USART1_RX", "I2C1_SDA"],
        "PB8": ["GPIO", "I2C1_SCL", "CAN1_RX", "TIM16_CH1"], "PB9": ["GPIO", "I2C1_SDA", "CAN1_TX", "SPI2_NSS"],
        "PB10": ["GPIO", "USART3_TX", "I2C2_SCL", "LPUART1_RX", "SPI2_SCK", "TIM2_CH3"],
        "PB11": ["GPIO", "USART3_RX", "I2C2_SDA", "LPUART1_TX", "TIM2_CH4"],
        "PB12": ["GPIO", "SPI2_NSS", "USART3_CK"], "PB13": ["GPIO", "SPI2_SCK", "I2C2_SCL", "USART3_CTS"],
        "PB14": ["GPIO", "SPI2_MISO", "I2C2_SDA", "USART3_RTS", "TIM15_CH1"],
        "PB15": ["GPIO", "SPI2_MOSI", "TIM15_CH2"],
        "PC13": ["GPIO"], "PC14": ["GPIO", "OSC32_IN"], "PC15": ["GPIO", "OSC32_OUT"],
        "PH0": ["GPIO", "OSC_IN"], "PH1": ["GPIO", "OSC_OUT"], "PH3": ["BOOT0"],
    },
    flash_kb=256, ram_kb=64,
)

# STM32G031 (LQFP32), alternate functions after DS12992 (common peripherals). PF2 is NRST; pins 22/23 are PA9/PA10
# or, remapped in SYSCFG, PA11/PA12 (the symbol names them "PA9/PA11", "PA10/PA12"); listed with their PA9/PA10
# functions. No BOOT0 pin: the part boots from flash by its option bytes (PA14-BOOT0 stays SWCLK).
STM32G031 = McuInfo(
    family="STM32G0", match=("STM32G031",), core="cortex-m0+",
    power_pins=("VDD",), ground_pins=("VSS",),
    alt={
        "PA0": ["GPIO", "ADC1_IN0", "USART2_CTS", "TIM2_CH1"],
        "PA1": ["GPIO", "ADC1_IN1", "SPI1_SCK", "USART2_RTS", "TIM2_CH2"],
        "PA2": ["GPIO", "ADC1_IN2", "USART2_TX", "LPUART1_TX", "SPI1_MOSI", "TIM2_CH3"],
        "PA3": ["GPIO", "ADC1_IN3", "USART2_RX", "LPUART1_RX", "SPI2_MISO", "TIM2_CH4"],
        "PA4": ["GPIO", "ADC1_IN4", "SPI1_NSS", "SPI2_MOSI", "TIM14_CH1"],
        "PA5": ["GPIO", "ADC1_IN5", "SPI1_SCK", "TIM2_CH1"],
        "PA6": ["GPIO", "ADC1_IN6", "SPI1_MISO", "TIM3_CH1", "TIM16_CH1"],
        "PA7": ["GPIO", "ADC1_IN7", "SPI1_MOSI", "TIM3_CH2", "TIM17_CH1"],
        "PA8": ["GPIO", "SPI2_NSS", "TIM1_CH1", "MCO"],
        "PA9/PA11": ["GPIO", "USART1_TX", "I2C1_SCL", "TIM1_CH2"],
        "PA10/PA12": ["GPIO", "USART1_RX", "I2C1_SDA", "TIM1_CH3"],
        "PA13": ["SWDIO"], "PA14": ["SWCLK"], "PA15": ["GPIO", "SPI1_NSS", "USART2_RX", "TIM2_CH1"],
        "PB0": ["GPIO", "ADC1_IN8", "SPI1_NSS", "TIM3_CH3"], "PB1": ["GPIO", "ADC1_IN9", "TIM3_CH4", "TIM14_CH1"],
        "PB2": ["GPIO", "ADC1_IN10", "SPI2_MISO", "LPUART1_TX"],
        "PB3": ["GPIO", "SPI1_SCK", "USART1_RTS", "TIM2_CH2"], "PB4": ["GPIO", "SPI1_MISO", "USART1_CTS", "TIM3_CH1"],
        "PB5": ["GPIO", "SPI1_MOSI", "TIM3_CH2", "LPTIM1_IN1"],
        "PB6": ["GPIO", "USART1_TX", "I2C1_SCL", "SPI2_MISO", "TIM1_CH3"],
        "PB7": ["GPIO", "USART1_RX", "I2C1_SDA", "SPI2_MOSI"],
        "PB8": ["GPIO", "SPI2_SCK", "I2C1_SCL", "TIM16_CH1"], "PB9": ["GPIO", "SPI2_NSS", "I2C1_SDA", "TIM17_CH1"],
        "PC6": ["GPIO", "TIM3_CH1", "TIM2_CH3"], "PC14": ["GPIO", "OSC32_IN"], "PC15": ["GPIO", "OSC32_OUT"],
        "PF2": ["NRST"],
    },
    flash_kb=64, ram_kb=8,
)

# RP2040: fixed function select per GPIO (datasheet §2.19.2); PWM on every GPIO, PIO on every GPIO.
_RP_F = {"UART0_TX": (0, 12, 16, 28), "UART0_RX": (1, 13, 17, 29), "UART1_TX": (4, 8, 20, 24),
         "UART1_RX": (5, 9, 21, 25), "I2C0_SDA": (0, 4, 8, 12, 16, 20, 24, 28), "I2C0_SCL": (1, 5, 9, 13, 17, 21, 25, 29),
         "I2C1_SDA": (2, 6, 10, 14, 18, 22, 26), "I2C1_SCL": (3, 7, 11, 15, 19, 23, 27),
         "SPI0_RX": (0, 4, 16, 20), "SPI0_CSN": (1, 5, 17, 21), "SPI0_SCK": (2, 6, 18, 22), "SPI0_TX": (3, 7, 19, 23),
         "SPI1_RX": (8, 12, 24, 28), "SPI1_CSN": (9, 13, 25, 29), "SPI1_SCK": (10, 14, 26), "SPI1_TX": (11, 15, 27)}


def _rp_name(n: int) -> str:
    return f"GPIO{n}/ADC{n - 26}" if n >= 26 else f"GPIO{n}"


RP2040 = McuInfo(
    family="RP2040", match=("RP2040",), core="cortex-m0plus",
    power_pins=("IOVDD", "DVDD", "ADC_AVDD", "USB_VDD", "VREG_VIN"), ground_pins=("GND",),
    alt={_rp_name(n): ["GPIO", "PWM", "PIO"] + [f for f, pins in _RP_F.items() if n in pins]
         + ([f"ADC{n - 26}"] if n >= 26 else []) for n in range(30)} | {"SWCLK": ["SWCLK"], "SWDIO": ["SWDIO"]},
    renode_platform="platforms/cpus/rp2040.repl", wokwi_board="board-pi-pico", flash_kb=16384, ram_kb=264,
)

_C3_GPIO = [*range(0, 11), 18, 19, 20, 21]
ESP32C3 = McuInfo(
    family="ESP32-C3", match=("ESP32-C3",), core="riscv32-imc",
    power_pins=("3V3",), ground_pins=("GND",),
    alt={**{f"IO{n}": ["GPIO", "I2C", "UART", "SPI", "PWM", "TWAI"] for n in _C3_GPIO if n not in (18, 19, 20, 21)},
         "IO18": ["GPIO", "USB_DN"], "IO19": ["GPIO", "USB_DP"],
         "IO20/RXD": ["GPIO", "UART0_RX"], "IO21/TXD": ["GPIO", "UART0_TX"]},
    flash_kb=4096, ram_kb=400, gpio_matrix=True,
)

# ESP32-C6-MINI-1: GPIO matrix (peripherals on any GPIO); ADC1 on IO0–IO6; USB-Serial-JTAG on IO12/IO13; UART0 on its
# own RXD0/TXD0 pins. Strapping: IO8 (high for download), IO9 (BOOT), IO15 (JTAG source, internal pull-up).
_C6_GPIO = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 12, 13, 14, 15, 18, 19, 20, 21, 22, 23)
ESP32C6 = McuInfo(
    family="ESP32-C6", match=("ESP32-C6",), core="riscv32-imac",
    power_pins=("3V3",), ground_pins=("GND",),
    alt={**{f"IO{n}": ["GPIO", "I2C", "UART", "SPI", "PWM", "TWAI"] + ([f"ADC1_CH{n}"] if n <= 6 else [])
            for n in _C6_GPIO if n not in (12, 13)},
         "IO12": ["GPIO", "USB_DN"], "IO13": ["GPIO", "USB_DP"],
         "RXD0": ["GPIO", "UART0_RX"], "TXD0": ["GPIO", "UART0_TX"]},
    flash_kb=4096, ram_kb=512, gpio_matrix=True,
)

MCUS = [STM32F103, STM32G431, STM32L433, STM32G031, RP2040, ESP32S3, ESP32C3, ESP32C6, ESP32, NRF52840]


def find_mcu(comp: Component) -> Optional[McuInfo]:
    ident = comp.ident()
    for m in MCUS:
        if any(k in ident for k in m.match):
            return m
    return None
