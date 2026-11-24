/*
 * HardForge portable HAL ("hf_hal").
 *
 * Firmware written against this API builds unchanged for:
 *   - the real target   (vhal/stm32/hf_hal_stm32.c, ESP-IDF / nRF ports)
 *   - the host simulator (vhal/host/hf_hal_host.c), where every call goes to
 *     HardForge's virtual board: virtual devices, virtual time, fault injection.
 *   - instruction-level emulators (Renode / QEMU / Wokwi) using the target port.
 */
#ifndef HF_HAL_H
#define HF_HAL_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define HF_INPUT  0
#define HF_OUTPUT 1

typedef struct {
    const char *name;   /* logical name from the netlist, e.g. "RELAY_CTRL" */
    char        port;   /* 'A'..'K' on STM32, '0' when not applicable       */
    uint8_t     num;    /* pin number within the port                        */
    uint8_t     dir;    /* HF_INPUT / HF_OUTPUT                              */
} hf_pin_t;

typedef enum {
    HF_OK          = 0,
    HF_ERR_NACK    = -1,
    HF_ERR_IO      = -2,
    HF_ERR_TIMEOUT = -3,
} hf_status_t;

void        hf_init(void);
void        hf_gpio_init(const hf_pin_t *pin);
void        hf_gpio_write(const hf_pin_t *pin, int level);
int         hf_gpio_read(const hf_pin_t *pin);

hf_status_t hf_i2c_write_read(int bus, uint8_t addr7,
                              const uint8_t *tx, size_t tx_len,
                              uint8_t *rx, size_t rx_len);

void        hf_uart_write(int port, const char *data, size_t len);
void        hf_uart_printf(int port, const char *fmt, ...)
#if defined(__GNUC__)
    __attribute__((format(printf, 2, 3)))
#endif
    ;

int         hf_adc_read_mv(const hf_pin_t *pin);

uint32_t    hf_millis(void);
void        hf_delay_ms(uint32_t ms);

/* Kick the watchdog (no-op on host unless the scenario enables a WDT). */
void        hf_watchdog_kick(void);

#ifdef __cplusplus
}
#endif
#endif /* HF_HAL_H */
