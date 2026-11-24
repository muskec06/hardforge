/*
 * STM32 (Cube HAL) port of hf_hal. Builds with arm-none-eabi-gcc together with
 * the CubeMX-generated init code; the same binary runs on silicon and in Renode.
 * Expects the Cube handles below to be defined/initialised by the project.
 */
#include "hf_hal.h"

#include <stdarg.h>
#include <stdio.h>

#include "stm32f1xx_hal.h"

extern I2C_HandleTypeDef  hi2c1;
extern I2C_HandleTypeDef  hi2c2;
extern UART_HandleTypeDef huart1;
extern UART_HandleTypeDef huart2;
extern IWDG_HandleTypeDef hiwdg;

static GPIO_TypeDef *port_of(char p) {
    switch (p) {
    case 'A': return GPIOA;
    case 'B': return GPIOB;
    case 'C': return GPIOC;
    case 'D': return GPIOD;
    default:  return NULL;
    }
}

static I2C_HandleTypeDef *i2c_of(int bus) { return bus == 2 ? &hi2c2 : &hi2c1; }
static UART_HandleTypeDef *uart_of(int port) { return port == 1 ? &huart1 : &huart2; }

void hf_init(void) { /* HAL_Init()/SystemClock_Config() are done by the Cube main */ }

void hf_gpio_init(const hf_pin_t *p) {
    GPIO_TypeDef *g = port_of(p->port);
    if (!g) return;
    GPIO_InitTypeDef cfg = {0};
    cfg.Pin   = (uint16_t)(1u << p->num);
    cfg.Mode  = p->dir == HF_OUTPUT ? GPIO_MODE_OUTPUT_PP : GPIO_MODE_INPUT;
    cfg.Pull  = GPIO_NOPULL;
    cfg.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(g, &cfg);
}

void hf_gpio_write(const hf_pin_t *p, int level) {
    GPIO_TypeDef *g = port_of(p->port);
    if (g) HAL_GPIO_WritePin(g, (uint16_t)(1u << p->num), level ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

int hf_gpio_read(const hf_pin_t *p) {
    GPIO_TypeDef *g = port_of(p->port);
    return g ? (HAL_GPIO_ReadPin(g, (uint16_t)(1u << p->num)) == GPIO_PIN_SET) : 0;
}

hf_status_t hf_i2c_write_read(int bus, uint8_t addr, const uint8_t *tx, size_t txn, uint8_t *rx, size_t rxn) {
    I2C_HandleTypeDef *h = i2c_of(bus);
    HAL_StatusTypeDef st = HAL_OK;
    if (txn) st = HAL_I2C_Master_Transmit(h, (uint16_t)(addr << 1), (uint8_t *)tx, (uint16_t)txn, 20);
    if (st == HAL_OK && rxn) st = HAL_I2C_Master_Receive(h, (uint16_t)(addr << 1), rx, (uint16_t)rxn, 20);
    if (st == HAL_OK) return HF_OK;
    if (HAL_I2C_GetError(h) & HAL_I2C_ERROR_AF) return HF_ERR_NACK;
    return st == HAL_TIMEOUT ? HF_ERR_TIMEOUT : HF_ERR_IO;
}

void hf_uart_write(int port, const char *data, size_t len) {
    HAL_UART_Transmit(uart_of(port), (uint8_t *)data, (uint16_t)len, 100);
}

void hf_uart_printf(int port, const char *fmt, ...) {
    char buf[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    if (n > 0) hf_uart_write(port, buf, (size_t)(n < (int)sizeof buf ? n : (int)sizeof buf - 1));
}

int hf_adc_read_mv(const hf_pin_t *p) { (void)p; return -1; /* bind to ADC channel in the project */ }

uint32_t hf_millis(void) { return HAL_GetTick(); }
void hf_delay_ms(uint32_t ms) { HAL_Delay(ms); }
void hf_watchdog_kick(void) { HAL_IWDG_Refresh(&hiwdg); }
