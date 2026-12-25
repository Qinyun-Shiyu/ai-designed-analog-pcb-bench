#ifndef BOARD_PINS_H
#define BOARD_PINS_H

/* Pinout & V2 Combined Board (combined-20261120) wiring map
 * Target MCU board : 鹿小班 STM32F407ZG-P1 (standalone or on F407-P1-Lab 9THT carrier)
 * Target AFE board : analog-suite-v2 V2 100x100 mm Combined Board (combined-20261120)
 *
 * IMPORTANT (V2 Combined Board pin order):
 *   T1-T4 J*03 (6P): 1=BIP, 2=GND, 3=ADC, 4=VDDA, 5=VREF, 6=EN
 *   T8    J805 (4P): 1=LOC, 2=0V,  3=MCU, 4=3V3
 *   (Do NOT confuse with V3-SMA R2 where J*03.4<->6 and J805.3<->4 are swapped!)
 *
 * Safety boundaries:
 *   - T5/T6/T7 and T8 integrator (J802/J803) are pure analog with BIPOLAR outputs (+/-2..3 V).
 *     NEVER wire them directly to STM32 ADC pins (0..3.3 V). Cascade them through T1-T4
 *     (keeping |BIP| <= 1.5 V) and sample via T1-T4 J*03.3 (OUT_ADC).
 *   - T1-T4 EN (PB0/PB1) defaults LOW at reset. Enable only after +/-5 V, VDDA, VREF settle.
 *   - PA4 (DAC1_OUT1) defaults High-Z analog at reset; only enabled during 'y' sweep or 'g' test.
 */

/* Primary T1-T4 OUT_ADC input: PA0 (ADC1_IN0) <- F407-P1-Lab J4.A0 <- V2 J*03.3 (ADC) */
#define FT_ADC_A_GPIO_PORT      GPIOA
#define FT_ADC_A_GPIO_PIN       GPIO_PIN_0
#define FT_ADC_A_CHANNEL        ADC_CHANNEL_0

/* Secondary ADC input: PA1 (ADC1_IN1 / ADC2_IN1) <- F407-P1-Lab J4.A1
 *   - In 2CH_STRESS mode: tie to GND or 3V3 to test ADC S&H settling residual.
 *   - In 2CH_SIMUL  mode: connect to 2nd filter J*03.3 (OUT_ADC) for zero-skew dual capture. */
#define FT_ADC_B_GPIO_PORT      GPIOA
#define FT_ADC_B_GPIO_PIN       GPIO_PIN_1
#define FT_ADC_B_CHANNEL        ADC_CHANNEL_1

/* T1-T4 TMUX1511 analog switch enables (reset LOW -> isolated):
 *   PB0 (F407-P1-Lab J2.43) -> Primary filter J*03.6 (EN)
 *   PB1 (F407-P1-Lab J2.46) -> Optional 2nd filter J*03.6 (EN) */
#define FT_EN_GPIO_PORT         GPIOB
#define FT_EN1_GPIO_PIN         GPIO_PIN_0
#define FT_EN2_GPIO_PIN         GPIO_PIN_1
#define FT_EN_ALL_PINS          (FT_EN1_GPIO_PIN | FT_EN2_GPIO_PIN)

/* T8 comparator isolated MCU output:
 *   PA8 (TIM1_CH1, AF1, F407-P1-Lab J3.17) <- V2 J805.3 (MCU, 3.3 V logic via SN74LVC1G125) */
#define FT_CMP_GPIO_PORT        GPIOA
#define FT_CMP_GPIO_PIN         GPIO_PIN_8
#define FT_CMP_GPIO_AF          GPIO_AF1_TIM1

/* Optional T8 unipolar hysteresis ramp / DC test source:
 *   PA4 (DAC_OUT1, F407-P1-Lab J5.D1) -> V2 J804.1 (CIN, JP802 3-5 unipolar mode) */
#define FT_DAC_GPIO_PORT        GPIOA
#define FT_DAC_GPIO_PIN         GPIO_PIN_4

/* USART1 console (115200 8N1): PA9 (TX) / PA10 (RX) -> F407-P1-Lab J6.TX / J6.RX */
#define FT_UART_GPIO_PORT       GPIOA
#define FT_UART_TX_PIN          GPIO_PIN_9
#define FT_UART_RX_PIN          GPIO_PIN_10
#define FT_UART_GPIO_AF         GPIO_AF7_USART1

/* On-board status LED on F407ZG-P1 (active-low): PC13 (tracks EN state) */
#define FT_LED_GPIO_PORT        GPIOC
#define FT_LED_GPIO_PIN         GPIO_PIN_13

#endif /* BOARD_PINS_H */
