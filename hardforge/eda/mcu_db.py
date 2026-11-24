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

NRF52840 = McuInfo(
    family="nRF52", match=("NRF52840", "NRF52832"), core="cortex-m4f",
    power_pins=("VDD", "VDDH"), ground_pins=("VSS", "GND"),
    alt={f"P0.{n:02d}": ["GPIO", "TWIM", "UARTE", "SPIM", "PWM"] for n in range(32)},
    renode_platform="platforms/cpus/nrf52840.repl", flash_kb=1024, ram_kb=256,
)

MCUS = [STM32F103, ESP32S3, ESP32, NRF52840]


def find_mcu(comp: Component) -> Optional[McuInfo]:
    ident = comp.ident()
    for m in MCUS:
        if any(k in ident for k in m.match):
            return m
    return None
