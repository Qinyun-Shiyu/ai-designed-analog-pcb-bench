#include "board_pins.h"
#include "filter_test_dsp.h"
#include "stm32f4xx_hal.h"

#include <stdio.h>
#include <string.h>

/* STM32F407ZG-P1 unified frontend verification firmware for analog-suite-v2 V2 Combined Board.
 *
 * Pinout (see Core/Inc/board_pins.h, matches F407-P1-Lab & V2 combined-20261120):
 *   PA0 (ADC1_IN0, J4.A0)     <- Filter J*03.3 (OUT_ADC, 0..3.3 V, ~1.65 V - BIP)
 *   PA1 (ADC1/2_IN1, J4.A1)   <- 2CH_STRESS rail (GND/3V3) OR 2nd filter J*03.3 (2CH_SIMUL)
 *   PB0 (GPIO Out, J2.43)     -> Filter J*03.6 (EN / TMUX1511, LOW at reset)
 *   PB1 (GPIO Out, J2.46)     -> Optional 2nd filter J*03.6 (EN2, LOW at reset)
 *   PA8 (TIM1_CH1, J3.17)     <- T8 J805.3 (OUT_MCU, 3.3 V logic via SN74LVC1G125)
 *   PA4 (DAC_OUT1, J5.D1)     -> Optional T8 J804.1 (CIN, JP802 3-5 unipolar sweep; Hi-Z at reset)
 *   PA9 / PA10 (J6.TX/RX)     -> USART1 115200 8N1 console
 *   PC13                      -> On-board LED (active-low on F407ZG-P1; tracks EN)
 *
 * Clocking:
 *   HSI 16 MHz -> PLL = 144 MHz SYSCLK, APB1 = 36 MHz, APB2 = 72 MHz,
 *   TIM1 = 144 MHz, TIM8 = 144 MHz, ADCCLK = 36 MHz.
 *   Exact integer sample rates: 10 kS/s (ARR=14399), 100 kS/s (ARR=1439), 800 kS/s (ARR=179).
 */

#define VREFINT_CAL_PTR ((const uint16_t *)0x1FFF7A2AU)

typedef enum {
    CAPTURE_1CH = 0,
    CAPTURE_2CH_STRESS = 1,
    CAPTURE_2CH_SIMUL = 2
} capture_mode_t;

typedef struct {
    const char *name;
    uint32_t target_fs_hz;
    size_t n_frames;
} preset_t;

typedef struct {
    uint32_t cycles;
    uint32_t hal_code;
} smp_option_t;

static const preset_t PRESETS[] = {
    {"T1_10kHz_LPF", 100000U, 2048U},
    {"T2_100kHz_LPF", 800000U, 2048U},
    {"DC_10kSps", 10000U, 1024U},
};

static const smp_option_t SMP_OPTIONS[] = {
    {28U, ADC_SAMPLETIME_28CYCLES}, /* PLAN.md spec: 777.8 ns @ 36 MHz */
    {3U, ADC_SAMPLETIME_3CYCLES},   /* Fast control: 83.3 ns @ 36 MHz */
    {15U, ADC_SAMPLETIME_15CYCLES}, /* Mid control:  416.7 ns @ 36 MHz */
    {56U, ADC_SAMPLETIME_56CYCLES}, /* Extra long:   1555.6 ns @ 36 MHz */
};

static const float DAC_TEST_VOLTS[] = {0.0f, 0.50f, 1.65f, 2.50f};

enum {
    NUM_PRESETS = (int)(sizeof(PRESETS) / sizeof(PRESETS[0])),
    NUM_SMP = (int)(sizeof(SMP_OPTIONS) / sizeof(SMP_OPTIONS[0])),
    NUM_DAC_STEPS = (int)(sizeof(DAC_TEST_VOLTS) / sizeof(DAC_TEST_VOLTS[0])),
    STREAM_INTERVAL_MS = 500U,
    EN_STAB_MS = 2U,    /* >= 1 ms required by PLAN.md 4.2 */
    EN_SWITCH_US = 50U  /* >= 10 us required by PLAN.md 4.2 */
};

static ADC_HandleTypeDef hadc1;
static ADC_HandleTypeDef hadc2;
static UART_HandleTypeDef huart1;

_Alignas(4) static uint16_t capture_buf[(FT_MAX_SAMPLES + FT_GUARD_SAMPLES) * 2U];
static float fft_scratch_re[FT_MAX_SAMPLES];
static float fft_scratch_im[FT_MAX_SAMPLES];

/* Debug-friendly live symbols for SWD/GDB inspection without UART. */
volatile ft_stats_t g_last_stats;
volatile ft_stats_t g_last_chb_stats;
volatile ft_dual_relation_t g_last_dual;
volatile ft_timing_t g_last_timing;
volatile ft_cmp_metrics_t g_last_cmp;
volatile ft_hyst_metrics_t g_last_hyst;
volatile uint32_t g_en_state;
volatile uint32_t g_capture_seq;
volatile uint32_t g_cmp_seq;
volatile uint32_t g_last_error;
volatile float g_vref_v = 3.300f;

static size_t g_preset_idx = 0U; /* Default: T1 100 kS/s */
static size_t g_smp_idx = 0U;    /* Default: 28 cycles (777.8 ns) */
static capture_mode_t g_cap_mode = CAPTURE_1CH;
static size_t g_dac_step_idx = 0U; /* 0 = OFF (Hi-Z analog) */
static uint8_t g_streaming = 0U;
static uint8_t g_cmp_streaming = 0U;

static const char *cap_mode_name(capture_mode_t m)
{
    switch (m) {
    case CAPTURE_2CH_STRESS:
        return "2CH_STRESS(PA1->PA0)";
    case CAPTURE_2CH_SIMUL:
        return "2CH_SIMUL(PA0,PA1)";
    default:
        return "1CH(PA0)";
    }
}

static const char *cap_mode_tag(capture_mode_t m)
{
    switch (m) {
    case CAPTURE_2CH_STRESS:
        return "2CH_STRESS";
    case CAPTURE_2CH_SIMUL:
        return "2CH_SIMUL";
    default:
        return "1CH";
    }
}

static const char *cmp_src_name(uint8_t src)
{
    switch (src) {
    case FT_CMP_SRC_PWM_IC:
        return "PWM_IC";
    case FT_CMP_SRC_GATED:
        return "GATED";
    default:
        return "NONE";
    }
}

static void fatal(uint32_t code)
{
    g_last_error = code;
    /* Fail-safe: disconnect analog switches and DAC before halting. */
    FT_EN_GPIO_PORT->BSRR = (uint32_t)FT_EN_ALL_PINS << 16U;
    DAC->CR = 0U;
    g_en_state = 0U;
    __disable_irq();
    for (;;) {
        __WFI();
    }
}

static void check(HAL_StatusTypeDef status, uint32_t code)
{
    if (status != HAL_OK) {
        fatal(code);
    }
}

static void send_text(const char *text)
{
    (void)HAL_UART_Transmit(&huart1, (const uint8_t *)text,
                            (uint16_t)strlen(text), 500U);
}

static void dwt_init(void)
{
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0U;
    DWT->CTRL |= DWT_CTRL_CYCCNTENA_Msk;
}

static void delay_us(uint32_t us)
{
    const uint32_t start = DWT->CYCCNT;
    const uint32_t cycles = us * (FT_TIMER_HZ / 1000000U);
    while ((uint32_t)(DWT->CYCCNT - start) < cycles) {
    }
}

static void clock_init(void)
{
    RCC_OscInitTypeDef osc = {0};
    RCC_ClkInitTypeDef clk = {0};
    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

    /* HSI 16 MHz / 8 * 144 / 2 = 144 MHz SYSCLK.
     * APB1 = 36 MHz, APB2 = 72 MHz -> TIM1/TIM8 = 144 MHz, ADCCLK = PCLK2/2 = 36 MHz. */
    osc.OscillatorType = RCC_OSCILLATORTYPE_HSI;
    osc.HSIState = RCC_HSI_ON;
    osc.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
    osc.PLL.PLLState = RCC_PLL_ON;
    osc.PLL.PLLSource = RCC_PLLSOURCE_HSI;
    osc.PLL.PLLM = 8;
    osc.PLL.PLLN = 144;
    osc.PLL.PLLP = RCC_PLLP_DIV2;
    osc.PLL.PLLQ = 6;
    check(HAL_RCC_OscConfig(&osc), 1U);

    clk.ClockType = RCC_CLOCKTYPE_SYSCLK | RCC_CLOCKTYPE_HCLK |
                    RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
    clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
    clk.APB1CLKDivider = RCC_HCLK_DIV4;
    clk.APB2CLKDivider = RCC_HCLK_DIV2;
    check(HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_4), 2U);
}

static void set_en_safe(uint8_t enable)
{
    TIM8->CR1 = 0U;
    if (enable != 0U) {
        /* PLAN.md 4.2: ensure >= 1 ms supply/VREF stability, then EN=1, wait >= 10 us. */
        HAL_Delay(EN_STAB_MS);
        FT_EN_GPIO_PORT->BSRR = FT_EN_ALL_PINS;
        FT_LED_GPIO_PORT->BSRR = (uint32_t)FT_LED_GPIO_PIN << 16U; /* Active-low LED ON */
        g_en_state = 1U;
        delay_us(EN_SWITCH_US);
    } else {
        /* PLAN.md 4.2: EN=0 and wait >= 10 us before power-down/disconnect. */
        FT_EN_GPIO_PORT->BSRR = (uint32_t)FT_EN_ALL_PINS << 16U;
        FT_LED_GPIO_PORT->BSRR = FT_LED_GPIO_PIN; /* Active-low LED OFF */
        g_en_state = 0U;
        delay_us(EN_SWITCH_US);
    }
}

static void dac_disable(void)
{
    DAC->CR = 0U;
    g_dac_step_idx = 0U;
}

static void dac_enable_code(uint16_t code)
{
    /* Enable DAC1 with output buffer ON (BOFF1 = 0, TEN1 = 0). */
    DAC->CR = DAC_CR_EN1;
    DAC->DHR12R1 = (uint32_t)(code & 0x0FFFU);
}

static void adc_configure_capture(void)
{
    ADC_ChannelConfTypeDef ch = {0};
    const uint32_t smp_hal = SMP_OPTIONS[g_smp_idx].hal_code;

    TIM8->CR1 = 0U;
    __HAL_ADC_DISABLE(&hadc1);
    __HAL_ADC_DISABLE(&hadc2);
    ADC->CCR &= ~(ADC_CCR_MULTI | ADC_CCR_DMA | ADC_CCR_DDS);

    if (g_cap_mode == CAPTURE_2CH_SIMUL) {
        ADC_MultiModeTypeDef mm = {0};

        hadc1.Instance = ADC1;
        hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
        hadc1.Init.Resolution = ADC_RESOLUTION_12B;
        hadc1.Init.ScanConvMode = DISABLE;
        hadc1.Init.ContinuousConvMode = DISABLE;
        hadc1.Init.DiscontinuousConvMode = DISABLE;
        hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_RISING;
        hadc1.Init.ExternalTrigConv = ADC_EXTERNALTRIGCONV_T8_TRGO;
        hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
        hadc1.Init.NbrOfConversion = 1U;
        hadc1.Init.DMAContinuousRequests = DISABLE;
        hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
        check(HAL_ADC_Init(&hadc1), 4U);

        ch.Channel = FT_ADC_A_CHANNEL;
        ch.Rank = 1U;
        ch.SamplingTime = smp_hal;
        check(HAL_ADC_ConfigChannel(&hadc1, &ch), 5U);

        hadc2.Instance = ADC2;
        hadc2.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
        hadc2.Init.Resolution = ADC_RESOLUTION_12B;
        hadc2.Init.ScanConvMode = DISABLE;
        hadc2.Init.ContinuousConvMode = DISABLE;
        hadc2.Init.DiscontinuousConvMode = DISABLE;
        hadc2.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
        hadc2.Init.ExternalTrigConv = ADC_SOFTWARE_START;
        hadc2.Init.DataAlign = ADC_DATAALIGN_RIGHT;
        hadc2.Init.NbrOfConversion = 1U;
        hadc2.Init.DMAContinuousRequests = DISABLE;
        hadc2.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
        check(HAL_ADC_Init(&hadc2), 4U);

        ch.Channel = FT_ADC_B_CHANNEL;
        ch.Rank = 1U;
        ch.SamplingTime = smp_hal;
        check(HAL_ADC_ConfigChannel(&hadc2, &ch), 5U);

        mm.Mode = ADC_DUALMODE_REGSIMULT;
        mm.DMAAccessMode = ADC_DMAACCESSMODE_2;
        mm.TwoSamplingDelay = ADC_TWOSAMPLINGDELAY_5CYCLES;
        check(HAL_ADCEx_MultiModeConfigChannel(&hadc1, &mm), 5U);

        __HAL_ADC_ENABLE(&hadc2);
        __HAL_ADC_ENABLE(&hadc1);
        delay_us(20U); /* tSTAB <= 3 us */
        return;
    }

    hadc1.Instance = ADC1;
    hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
    hadc1.Init.Resolution = ADC_RESOLUTION_12B;
    hadc1.Init.ScanConvMode = (g_cap_mode == CAPTURE_2CH_STRESS) ? ENABLE : DISABLE;
    hadc1.Init.ContinuousConvMode = DISABLE;
    hadc1.Init.DiscontinuousConvMode = DISABLE;
    hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_RISING;
    hadc1.Init.ExternalTrigConv = ADC_EXTERNALTRIGCONV_T8_TRGO;
    hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
    hadc1.Init.NbrOfConversion = (g_cap_mode == CAPTURE_2CH_STRESS) ? 2U : 1U;
    hadc1.Init.DMAContinuousRequests = DISABLE;
    hadc1.Init.EOCSelection = ADC_EOC_SEQ_CONV;
    check(HAL_ADC_Init(&hadc1), 4U);

    if (g_cap_mode == CAPTURE_2CH_STRESS) {
        /* Rank 1 = PA1 (stress rail), Rank 2 = PA0 (OUT_ADC) for back-to-back settling test. */
        ch.Channel = FT_ADC_B_CHANNEL;
        ch.Rank = 1U;
        ch.SamplingTime = smp_hal;
        check(HAL_ADC_ConfigChannel(&hadc1, &ch), 5U);

        ch.Channel = FT_ADC_A_CHANNEL;
        ch.Rank = 2U;
        ch.SamplingTime = smp_hal;
        check(HAL_ADC_ConfigChannel(&hadc1, &ch), 5U);
    } else {
        ch.Channel = FT_ADC_A_CHANNEL;
        ch.Rank = 1U;
        ch.SamplingTime = smp_hal;
        check(HAL_ADC_ConfigChannel(&hadc1, &ch), 5U);
    }

    __HAL_ADC_ENABLE(&hadc1);
    delay_us(20U); /* tSTAB <= 3 us */
}

static void peripherals_init(void)
{
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();
    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_DMA2_CLK_ENABLE();
    __HAL_RCC_ADC1_CLK_ENABLE();
    __HAL_RCC_ADC2_CLK_ENABLE();
    __HAL_RCC_TIM1_CLK_ENABLE();
    __HAL_RCC_TIM8_CLK_ENABLE();
    __HAL_RCC_USART1_CLK_ENABLE();
    RCC->APB1ENR |= RCC_APB1ENR_DACEN;

    /* Drive PB0/PB1 (EN1/EN2) LOW and PC13 (LED) HIGH (off) BEFORE enabling output drivers. */
    FT_EN_GPIO_PORT->BSRR = (uint32_t)FT_EN_ALL_PINS << 16U;
    FT_LED_GPIO_PORT->BSRR = FT_LED_GPIO_PIN;
    g_en_state = 0U;

    gpio.Pin = FT_EN_ALL_PINS;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(FT_EN_GPIO_PORT, &gpio);

    gpio.Pin = FT_LED_GPIO_PIN;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(FT_LED_GPIO_PORT, &gpio);

    /* PA0 = OUT_ADC A, PA1 = OUT_ADC B / stress rail, PA4 = DAC_OUT1 (High-Z while DAC off). */
    gpio.Pin = FT_ADC_A_GPIO_PIN | FT_ADC_B_GPIO_PIN | FT_DAC_GPIO_PIN;
    gpio.Mode = GPIO_MODE_ANALOG;
    gpio.Pull = GPIO_NOPULL;
    HAL_GPIO_Init(GPIOA, &gpio);
    dac_disable();

    /* PA8 = TIM1_CH1 for T8 OUT_MCU (pulldown keeps pin cleanly LOW when unplugged). */
    gpio.Pin = FT_CMP_GPIO_PIN;
    gpio.Mode = GPIO_MODE_AF_PP;
    gpio.Pull = GPIO_PULLDOWN;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH;
    gpio.Alternate = FT_CMP_GPIO_AF;
    HAL_GPIO_Init(FT_CMP_GPIO_PORT, &gpio);

    /* USART1 on PA9 (TX) / PA10 (RX). */
    gpio.Pin = FT_UART_TX_PIN | FT_UART_RX_PIN;
    gpio.Mode = GPIO_MODE_AF_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_HIGH;
    gpio.Alternate = FT_UART_GPIO_AF;
    HAL_GPIO_Init(FT_UART_GPIO_PORT, &gpio);

    huart1.Instance = USART1;
    huart1.Init.BaudRate = 115200U;
    huart1.Init.WordLength = UART_WORDLENGTH_8B;
    huart1.Init.StopBits = UART_STOPBITS_1;
    huart1.Init.Parity = UART_PARITY_NONE;
    huart1.Init.Mode = UART_MODE_TX_RX;
    huart1.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart1.Init.OverSampling = UART_OVERSAMPLING_16;
    check(HAL_UART_Init(&huart1), 3U);

    TIM1->CR1 = 0U;
    TIM8->CR1 = 0U;
    TIM8->CR2 = 0U;
    TIM8->PSC = 0U;

    hadc2.Instance = ADC2;
    adc_configure_capture();
}

static int run_capture(ft_timing_t *out_timing, size_t *out_frames)
{
    const preset_t *preset = &PRESETS[g_preset_idx];
    const uint32_t seq_channels = (g_cap_mode == CAPTURE_2CH_STRESS) ? 2U : 1U;
    const ft_timing_t timing = ft_plan_timing(
        preset->target_fs_hz, SMP_OPTIONS[g_smp_idx].cycles,
        seq_channels, FT_TIMER_HZ, FT_ADCCLK_HZ);
    if (timing.period_ticks == 0U) {
        g_last_error = 20U;
        return -1;
    }

    const size_t total_frames = preset->n_frames + FT_GUARD_SAMPLES;

    TIM8->CR1 = 0U;
    TIM8->CR2 = 0U;

    DMA2_Stream0->CR = 0U;
    while ((DMA2_Stream0->CR & DMA_SxCR_EN) != 0U) {
    }
    DMA2->LIFCR = DMA_LIFCR_CTCIF0 | DMA_LIFCR_CHTIF0 | DMA_LIFCR_CTEIF0 |
                  DMA_LIFCR_CDMEIF0 | DMA_LIFCR_CFEIF0;

    if (g_cap_mode == CAPTURE_2CH_SIMUL) {
        /* Dual regular simultaneous DMA Mode 2: 32-bit word = (ADC2 << 16) | ADC1. */
        DMA2_Stream0->PAR = (uint32_t)&ADC->CDR;
        DMA2_Stream0->M0AR = (uint32_t)capture_buf;
        DMA2_Stream0->NDTR = (uint32_t)total_frames;
        DMA2_Stream0->FCR = 0U;
        DMA2_Stream0->CR = (0U << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_PL_1 |
                           DMA_SxCR_MSIZE_1 | DMA_SxCR_PSIZE_1 | DMA_SxCR_MINC;
        DMA2_Stream0->CR |= DMA_SxCR_EN;

        ADC->CCR &= ~(ADC_CCR_DMA | ADC_CCR_DDS);
        ADC1->SR = 0U;
        ADC2->SR = 0U;
        ADC->CCR |= ADC_CCR_DMA_1;
    } else {
        const uint32_t stride = (g_cap_mode == CAPTURE_2CH_STRESS) ? 2U : 1U;
        const uint32_t total_halfwords = (uint32_t)(total_frames * stride);

        DMA2_Stream0->PAR = (uint32_t)&ADC1->DR;
        DMA2_Stream0->M0AR = (uint32_t)capture_buf;
        DMA2_Stream0->NDTR = total_halfwords;
        DMA2_Stream0->FCR = 0U;
        DMA2_Stream0->CR = (0U << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_PL_1 |
                           DMA_SxCR_MSIZE_0 | DMA_SxCR_PSIZE_0 | DMA_SxCR_MINC;
        DMA2_Stream0->CR |= DMA_SxCR_EN;

        /* RM0090 13.8.1: toggle DMA bit to re-arm one-shot DMA when DDS = 0. */
        ADC1->CR2 &= ~(ADC_CR2_DMA | ADC_CR2_DDS);
        ADC1->SR = 0U;
        ADC1->CR2 |= ADC_CR2_DMA;
    }

    /* Load ARR before enabling TRGO so EGR.UG does not emit a premature trigger. */
    TIM8->CNT = 0U;
    TIM8->ARR = timing.period_ticks - 1U;
    TIM8->EGR = TIM_EGR_UG;
    TIM8->SR = 0U;
    TIM8->CR2 = TIM_CR2_MMS_1; /* Update event -> TRGO */
    TIM8->CR1 = TIM_CR1_CEN;

    const uint32_t expected_ms =
        (uint32_t)(((uint64_t)total_frames * 1000U) / timing.actual_fs_hz) + 250U;
    const uint32_t start = HAL_GetTick();
    uint32_t status = 0U;
    do {
        status = DMA2->LISR & (DMA_LISR_TCIF0 | DMA_LISR_TEIF0 | DMA_LISR_DMEIF0);
        if ((uint32_t)(HAL_GetTick() - start) > expected_ms) {
            TIM8->CR1 = 0U;
            DMA2_Stream0->CR = 0U;
            g_last_error = 21U;
            return -2;
        }
    } while (status == 0U);

    TIM8->CR1 = 0U;
    const uint32_t ovr = (ADC1->SR & ADC_SR_OVR) |
                         ((g_cap_mode == CAPTURE_2CH_SIMUL) ? (ADC2->SR & ADC_SR_OVR) : 0U);
    if (status != DMA_LISR_TCIF0 || ovr != 0U) {
        g_last_error = 0x100U | status | (ovr ? 0x80000000U : 0U);
        return -3;
    }

    *out_timing = timing;
    *out_frames = preset->n_frames;
    g_last_timing = timing;
    return 0;
}

static void measure_vrefint(void)
{
    ADC_ChannelConfTypeDef ch = {0};
    TIM8->CR1 = 0U;
    __HAL_ADC_DISABLE(&hadc1);
    __HAL_ADC_DISABLE(&hadc2);
    ADC->CCR &= ~(ADC_CCR_MULTI | ADC_CCR_DMA | ADC_CCR_DDS);

    hadc1.Instance = ADC1;
    hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
    hadc1.Init.Resolution = ADC_RESOLUTION_12B;
    hadc1.Init.ScanConvMode = DISABLE;
    hadc1.Init.ContinuousConvMode = DISABLE;
    hadc1.Init.DiscontinuousConvMode = DISABLE;
    hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_NONE;
    hadc1.Init.ExternalTrigConv = ADC_SOFTWARE_START;
    hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
    hadc1.Init.NbrOfConversion = 1U;
    hadc1.Init.DMAContinuousRequests = DISABLE;
    hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    check(HAL_ADC_Init(&hadc1), 6U);

    /* 480 cycles @ 36 MHz = 13.3 us (> 10 us datasheet minimum for VREFINT). */
    ch.Channel = ADC_CHANNEL_VREFINT;
    ch.Rank = 1U;
    ch.SamplingTime = ADC_SAMPLETIME_480CYCLES;
    check(HAL_ADC_ConfigChannel(&hadc1, &ch), 7U);

    ADC->CCR |= ADC_CCR_TSVREFE;
    __HAL_ADC_ENABLE(&hadc1);
    HAL_Delay(1U);

    uint32_t sum = 0U;
    const uint32_t discard = 4U;
    const uint32_t samples = 64U;
    for (uint32_t i = 0U; i < discard + samples; ++i) {
        ADC1->SR = 0U;
        ADC1->CR2 |= ADC_CR2_SWSTART;
        const uint32_t t0 = HAL_GetTick();
        while ((ADC1->SR & ADC_SR_EOC) == 0U) {
            if ((uint32_t)(HAL_GetTick() - t0) > 20U) {
                break;
            }
        }
        const uint16_t raw = (uint16_t)(ADC1->DR & 0x0FFFU);
        if (i >= discard) {
            sum += raw;
        }
    }

    ADC->CCR &= ~ADC_CCR_TSVREFE;
    adc_configure_capture();

    const uint16_t cal = *VREFINT_CAL_PTR;
    const float mean = (float)sum / (float)samples;
    const float est = ft_estimate_vdda(cal, mean);
    char line[160];
    if (est >= 2.50f && est <= 3.65f) {
        g_vref_v = est;
        snprintf(line, sizeof(line),
                 "# VREFINT cal=%u raw_mean=%.2f -> VDDA_est=%.4f V (applied)\r\n",
                 (unsigned)cal, (double)mean, (double)est);
    } else {
        snprintf(line, sizeof(line),
                 "# VREFINT cal=%u raw_mean=%.2f -> est=%.4f V (out of range, kept %.4f V)\r\n",
                 (unsigned)cal, (double)mean, (double)est, (double)g_vref_v);
    }
    send_text(line);
}

static uint8_t cmp_read_level(void)
{
    uint32_t ones = 0U;
    for (uint32_t i = 0U; i < 3U; ++i) {
        if ((FT_CMP_GPIO_PORT->IDR & FT_CMP_GPIO_PIN) != 0U) {
            ++ones;
        }
        if (i < 2U) {
            delay_us(2U);
        }
    }
    return (ones >= 2U) ? 1U : 0U;
}

static void measure_t8_comparator(void)
{
    const uint8_t level = cmp_read_level();

    /* Phase 1: 100 ms hardware gated edge count via TIM1 External Clock Mode 1 (TI1FP1). */
    TIM1->CR1 = 0U;
    TIM1->CCER = 0U;
    TIM1->PSC = 0U;
    TIM1->ARR = 0xFFFFU;
    TIM1->CCMR1 = TIM_CCMR1_CC1S_0; /* IC1 -> TI1, no digital filter */
    TIM1->SMCR = TIM_SMCR_SMS_0 | TIM_SMCR_SMS_1 | TIM_SMCR_SMS_2 |
                 TIM_SMCR_TS_2 | TIM_SMCR_TS_0; /* External clock mode 1 on TI1FP1 */
    TIM1->EGR = TIM_EGR_UG;
    TIM1->SR = 0U;

    const uint32_t gate_target = FT_TIMER_HZ / 10U; /* 100 ms @ 144 MHz */
    uint32_t overflows = 0U;
    const uint32_t t0 = DWT->CYCCNT;
    TIM1->CR1 = TIM_CR1_CEN;
    while ((uint32_t)(DWT->CYCCNT - t0) < gate_target) {
        if ((TIM1->SR & TIM_SR_UIF) != 0U) {
            TIM1->SR = ~TIM_SR_UIF;
            ++overflows;
        }
    }
    TIM1->CR1 = 0U;
    const uint32_t gate_cycles = (uint32_t)(DWT->CYCCNT - t0);
    if ((TIM1->SR & TIM_SR_UIF) != 0U) {
        TIM1->SR = ~TIM_SR_UIF;
        ++overflows;
    }
    const uint32_t gate_edges = (overflows << 16U) | (TIM1->CNT & 0xFFFFU);
    const float est_freq =
        (gate_edges > 0U && gate_cycles > 0U)
            ? ((float)gate_edges * (float)FT_TIMER_HZ / (float)gate_cycles)
            : 0.0f;

    /* Phase 2: Auto-prescaled TIM1 PWM-Input for fine period + duty measurement (<= 2.5 MHz). */
    uint16_t psc = 0U;
    float avg_period = 0.0f;
    float avg_high = 0.0f;
    uint8_t ic_valid = 0U;

    if (est_freq <= 2500000.0f) {
        psc = ft_plan_ic_psc(est_freq, FT_TIMER_HZ);
        TIM1->CR1 = 0U;
        TIM1->CCER = 0U;
        TIM1->PSC = psc;
        TIM1->ARR = 0xFFFFU;
        TIM1->CCMR1 = TIM_CCMR1_CC1S_0 | TIM_CCMR1_CC2S_1; /* IC1=TI1, IC2=TI1 */
        TIM1->SMCR = TIM_SMCR_TS_2 | TIM_SMCR_TS_0 | TIM_SMCR_SMS_2; /* Reset on TI1FP1 */
        TIM1->CCER = TIM_CCER_CC1E | TIM_CCER_CC2E | TIM_CCER_CC2P;  /* IC1 rise, IC2 fall */
        TIM1->EGR = TIM_EGR_UG;
        TIM1->SR = 0U;
        TIM1->CR1 = TIM_CR1_URS | TIM_CR1_CEN; /* URS=1 so slave reset never sets UIF */

        const uint32_t timeout_ms = (gate_edges == 0U) ? 400U : 250U;
        const uint32_t t_start = HAL_GetTick();
        uint8_t synced = 0U;
        while ((uint32_t)(HAL_GetTick() - t_start) < timeout_ms) {
            if ((TIM1->SR & TIM_SR_CC1IF) != 0U) {
                (void)TIM1->CCR1;
                (void)TIM1->CCR2;
                TIM1->SR = 0U;
                synced = 1U;
                break;
            }
        }

        if (synced != 0U) {
            const uint32_t target_n =
                (est_freq >= 1000.0f) ? 16U : ((est_freq >= 50.0f) ? 4U : 2U);
            uint64_t sum_per = 0U;
            uint64_t sum_hi = 0U;
            uint32_t got = 0U;
            while (got < target_n && (uint32_t)(HAL_GetTick() - t_start) < timeout_ms) {
                if ((TIM1->SR & TIM_SR_CC1IF) != 0U) {
                    const uint32_t sr = TIM1->SR;
                    const uint32_t hi = TIM1->CCR2;
                    const uint32_t per = TIM1->CCR1;
                    if ((sr & (TIM_SR_UIF | TIM_SR_CC1OF)) != 0U) {
                        TIM1->SR = 0U;
                    } else if (per > 0U && hi <= per) {
                        sum_per += per;
                        sum_hi += hi;
                        ++got;
                    }
                }
            }
            if (got > 0U) {
                avg_period = (float)sum_per / (float)got;
                avg_high = (float)sum_hi / (float)got;
                ic_valid = 1U;
            }
        }
        TIM1->CR1 = 0U;
    }

    const ft_cmp_metrics_t m = ft_compute_cmp_metrics(
        gate_edges, gate_cycles, psc, avg_period, avg_high, ic_valid, level, FT_TIMER_HZ);
    g_last_cmp = m;
    __DMB();
    ++g_cmp_seq;

    char line[224];
    if (m.valid == 0U) {
        snprintf(line, sizeof(line),
                 "# T8_CMP seq=%lu NO_EDGES static_level=%u (check J805.3->PA8, J805.4<-3V3, T8 +/-5V)\r\n",
                 (unsigned long)g_cmp_seq, (unsigned)m.level);
    } else if (m.duty_valid != 0U) {
        snprintf(line, sizeof(line),
                 "# T8_CMP seq=%lu src=%s edges_100ms=%lu freq=%.3fHz period=%.3fus high=%.3fus duty=%.2f%% lvl=%u\r\n",
                 (unsigned long)g_cmp_seq, cmp_src_name(m.src),
                 (unsigned long)m.gate_edges, (double)m.freq_hz,
                 (double)m.period_us, (double)m.high_us,
                 (double)m.duty_pct, (unsigned)m.level);
    } else {
        snprintf(line, sizeof(line),
                 "# T8_CMP seq=%lu src=%s edges_100ms=%lu freq=%.1fHz period=%.4fus duty=N/A(>2.5MHz) lvl=%u\r\n",
                 (unsigned long)g_cmp_seq, cmp_src_name(m.src),
                 (unsigned long)m.gate_edges, (double)m.freq_hz,
                 (double)m.period_us, (unsigned)m.level);
    }
    send_text(line);
}

static void sweep_t8_hysteresis(void)
{
    TIM1->CR1 = 0U;

    /* Stay inside STM32F407 DAC buffer linear region [0.30 V .. VREF - 0.30 V]. */
    float lo_f = (0.30f / g_vref_v) * (float)FT_ADC_MAX_CODE;
    float hi_f = ((g_vref_v - 0.30f) / g_vref_v) * (float)FT_ADC_MAX_CODE;
    if (lo_f < 250.0f) {
        lo_f = 250.0f;
    }
    if (hi_f > 3845.0f) {
        hi_f = 3845.0f;
    }
    const uint16_t code_lo = (uint16_t)lo_f;
    const uint16_t code_hi = (uint16_t)hi_f;

    /* Ramp UP: code_lo -> code_hi */
    dac_enable_code(code_lo);
    HAL_Delay(2U);
    const uint8_t lo_lvl = cmp_read_level();
    uint8_t found_up = 0U;
    uint8_t up_fell = 0U;
    uint16_t up_code = 0U;
    for (uint32_t c = code_lo; c <= code_hi; ++c) {
        DAC->DHR12R1 = c;
        delay_us(20U);
        const uint8_t lvl = cmp_read_level();
        if (lvl != lo_lvl) {
            found_up = 1U;
            up_code = (uint16_t)c;
            up_fell = (lo_lvl == 1U && lvl == 0U) ? 1U : 0U;
            break;
        }
    }

    /* Ramp DOWN: code_hi -> code_lo */
    DAC->DHR12R1 = code_hi;
    HAL_Delay(2U);
    const uint8_t hi_lvl = cmp_read_level();
    uint8_t found_dn = 0U;
    uint16_t dn_code = 0U;
    for (int32_t c = (int32_t)code_hi; c >= (int32_t)code_lo; --c) {
        DAC->DHR12R1 = (uint32_t)c;
        delay_us(20U);
        const uint8_t lvl = cmp_read_level();
        if (lvl != hi_lvl) {
            found_dn = 1U;
            dn_code = (uint16_t)c;
            break;
        }
    }

    /* Always restore PA4 to safe High-Z analog after sweep. */
    dac_disable();

    const ft_hyst_metrics_t h =
        ft_compute_hyst_metrics(found_up, up_code, up_fell, found_dn, dn_code, g_vref_v);
    g_last_hyst = h;

    char line[256];
    if (h.valid == 0U) {
        snprintf(line, sizeof(line),
                 "# T8_HYST FAIL (lo_lvl=%u hi_lvl=%u found_up=%u found_dn=%u)\r\n"
                 "#   Check: PA4(J5.D1)->J804.1(CIN), JP802 3-5 ONLY (unipolar), J805.3->PA8, J805.4<-3V3\r\n",
                 (unsigned)lo_lvl, (unsigned)hi_lvl, (unsigned)found_up, (unsigned)found_dn);
    } else {
        snprintf(line, sizeof(line),
                 "# T8_HYST pol=%s Vth_up=%.4fV(code=%u) Vth_dn=%.4fV(code=%u) center=%.4fV hyst_half=%.2fmV (VREF=%.4fV)\r\n"
                 "#   Ref (PLAN.md 8 unipolar typ): Vth_up~1.6835V Vth_dn~1.6185V half~32.5mV (INV)\r\n",
                 h.inverting ? "INV(1->0)" : "NONINV(0->1)",
                 (double)h.v_th_up_v, (unsigned)h.up_code,
                 (double)h.v_th_dn_v, (unsigned)h.dn_code,
                 (double)h.v_center_v, (double)h.v_hyst_half_mv,
                 (double)g_vref_v);
    }
    send_text(line);
}

static void cycle_dac_test(void)
{
    g_dac_step_idx = (g_dac_step_idx + 1U) % NUM_DAC_STEPS;
    char line[128];
    if (g_dac_step_idx == 0U) {
        dac_disable();
        send_text("# DAC PA4(J5.D1) = OFF (Hi-Z analog)\r\n");
    } else {
        const float target_v = DAC_TEST_VOLTS[g_dac_step_idx];
        float code_f = (target_v / g_vref_v) * (float)FT_ADC_MAX_CODE;
        if (code_f < 0.0f) {
            code_f = 0.0f;
        }
        if (code_f > 4095.0f) {
            code_f = 4095.0f;
        }
        const uint16_t code = (uint16_t)(code_f + 0.5f);
        dac_enable_code(code);
        snprintf(line, sizeof(line),
                 "# DAC PA4(J5.D1) = %.3f V (code=%u @ VREF=%.4fV)\r\n",
                 (double)target_v, (unsigned)code, (double)g_vref_v);
        send_text(line);
    }
}

static void print_config(void)
{
    const preset_t *p = &PRESETS[g_preset_idx];
    const uint32_t seq_channels = (g_cap_mode == CAPTURE_2CH_STRESS) ? 2U : 1U;
    const ft_timing_t t = ft_plan_timing(
        p->target_fs_hz, SMP_OPTIONS[g_smp_idx].cycles,
        seq_channels, FT_TIMER_HZ, FT_ADCCLK_HZ);
    char line[256];
    snprintf(line, sizeof(line),
             "# cfg preset=%s req_fs=%luHz actual_fs=%luHz%s N=%u smp=%lucyc(%.1fns) mode=%s EN=%lu DAC=%s VREF=%.4fV\r\n",
             p->name,
             (unsigned long)p->target_fs_hz,
             (unsigned long)t.actual_fs_hz,
             t.clamped ? "(CLAMPED)" : "",
             (unsigned)p->n_frames,
             (unsigned long)SMP_OPTIONS[g_smp_idx].cycles,
             (double)((float)SMP_OPTIONS[g_smp_idx].cycles * (1000.0f / 36.0f)),
             cap_mode_name(g_cap_mode),
             (unsigned long)g_en_state,
             (g_dac_step_idx == 0U) ? "OFF" : "ON",
             (double)g_vref_v);
    send_text(line);
}

static void run_dac_loopback(void)
{
    const preset_t *preset = &PRESETS[g_preset_idx];
    const ft_timing_t timing = ft_plan_timing(
        preset->target_fs_hz, SMP_OPTIONS[g_smp_idx].cycles,
        1U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    if (timing.period_ticks == 0U) {
        send_text("# LOOPBACK_ERR invalid timing\r\n");
        return;
    }

    ADC_ChannelConfTypeDef ch = {0};
    TIM8->CR1 = 0U;
    TIM8->CR2 = 0U;
    __HAL_ADC_DISABLE(&hadc1);
    __HAL_ADC_DISABLE(&hadc2);
    ADC->CCR &= ~(ADC_CCR_MULTI | ADC_CCR_DMA | ADC_CCR_DDS);

    hadc1.Instance = ADC1;
    hadc1.Init.ClockPrescaler = ADC_CLOCK_SYNC_PCLK_DIV2;
    hadc1.Init.Resolution = ADC_RESOLUTION_12B;
    hadc1.Init.ScanConvMode = DISABLE;
    hadc1.Init.ContinuousConvMode = DISABLE;
    hadc1.Init.DiscontinuousConvMode = DISABLE;
    hadc1.Init.ExternalTrigConvEdge = ADC_EXTERNALTRIGCONVEDGE_RISING;
    hadc1.Init.ExternalTrigConv = ADC_EXTERNALTRIGCONV_T8_TRGO;
    hadc1.Init.DataAlign = ADC_DATAALIGN_RIGHT;
    hadc1.Init.NbrOfConversion = 1U;
    hadc1.Init.DMAContinuousRequests = DISABLE;
    hadc1.Init.EOCSelection = ADC_EOC_SINGLE_CONV;
    check(HAL_ADC_Init(&hadc1), 4U);

    ch.Channel = FT_ADC_A_CHANNEL;
    ch.Rank = 1U;
    ch.SamplingTime = SMP_OPTIONS[g_smp_idx].hal_code;
    check(HAL_ADC_ConfigChannel(&hadc1, &ch), 5U);

    ADC1->CR2 &= ~(ADC_CR2_DMA | ADC_CR2_DDS);
    __HAL_ADC_ENABLE(&hadc1);
    delay_us(20U);

    /* Enable DAC1 on PA4 (J5.D1) with output buffer ON; starts at mid-scale 1.65 V. */
    dac_enable_code(2048U);

    char line[220];
    snprintf(line, sizeof(line),
             "# LOOPBACK_ON PA0(ADC1)->PA4(DAC_OUT1/J5.D1) fs=%luHz smp=%lucyc EN=%lu\r\n"
             "#   Press 'e'=EN1, 'd'=EN0, any other key=EXIT (DAC->Hi-Z)\r\n",
             (unsigned long)timing.actual_fs_hz,
             (unsigned long)SMP_OPTIONS[g_smp_idx].cycles,
             (unsigned long)g_en_state);
    send_text(line);
    if (g_en_state == 0U) {
        send_text("#   NOTE: EN=0 right now; press 'e' to pull PB0 HIGH (TMUX1511 ON)\r\n");
    }

    ADC1->SR = 0U;
    TIM8->CNT = 0U;
    TIM8->ARR = timing.period_ticks - 1U;
    TIM8->EGR = TIM_EGR_UG;
    TIM8->SR = 0U;
    TIM8->CR2 = TIM_CR2_MMS_1; /* Update event -> TRGO */
    TIM8->CR1 = TIM_CR1_CEN;

    for (;;) {
        const uint32_t sr = ADC1->SR;
        if ((sr & ADC_SR_EOC) != 0U) {
            const uint16_t code = (uint16_t)(ADC1->DR & 0x0FFFU);
            DAC->DHR12R1 = (uint32_t)code;
        }
        if ((sr & ADC_SR_OVR) != 0U) {
            ADC1->SR = ~ADC_SR_OVR;
        }
        if ((USART1->SR & USART_SR_RXNE) != 0U) {
            const uint8_t k = (uint8_t)(USART1->DR & 0xFFU);
            if (k == 'e' || k == 'E') {
                set_en_safe(1U);
                ADC1->SR = 0U;
                TIM8->CNT = 0U;
                TIM8->CR1 = TIM_CR1_CEN;
                send_text("# EN=1 (PB0+PB1 HIGH, loopback active)\r\n");
            } else if (k == 'd' || k == 'D') {
                set_en_safe(0U);
                ADC1->SR = 0U;
                TIM8->CNT = 0U;
                TIM8->CR1 = TIM_CR1_CEN;
                send_text("# EN=0 (PB0+PB1 LOW, loopback active)\r\n");
            } else if (k == '\r' || k == '\n') {
                continue;
            } else {
                break;
            }
        }
    }

    TIM8->CR1 = 0U;
    dac_disable();
    adc_configure_capture();
    send_text("# LOOPBACK_OFF (DAC PA4 -> Hi-Z)\r\n");
    print_config();
}

static void print_help(void)
{
    send_text(
        "\r\n# === STM32F407ZG-P1 T1-T8 V2 Frontend Test Firmware ===\r\n"
        "# V2 Combined Board Wiring (combined-20261120 + F407-P1-Lab):\r\n"
        "#   T1-T4 : PA0(J4.A0)<-J*03.3(ADC)  PB0(J2.43)->J*03.6(EN)  3V3->J*03.4+5(VDDA+VREF)  GND->J*03.2\r\n"
        "#   2ndCh : PA1(J4.A1)<-GND/3V3 (stress) or 2nd J*03.3 (simul)  PB1(J2.46)->2nd J*03.6(EN2)\r\n"
        "#   T8    : PA8(J3.17)<-J805.3(MCU)  3V3->J805.4(3V3)  GND->J805.2(0V)\r\n"
        "#   T8Hyst: PA4(J5.D1)->J804.1(CIN) with JP802 3-5 ONLY (unipolar 0..3.3V)\r\n"
        "#   NOTE  : T5/T6/T7/T8-INT outputs are BIPOLAR (+/-2..3V) -> NEVER connect directly to PA0/PA1;\r\n"
        "#           cascade through T1/T2 (|BIP|<=1.5V) to measure with STM32 ADC.\r\n"
        "# Keys:\r\n"
        "#   e / d : Safe EN=1 / EN=0 on PB0+PB1 (2 ms stab + 50 us switch guard)\r\n"
        "#   1/2/3 : Presets T1(100kS/s,2048) / T2(800kS/s,2048) / DC(10kS/s,1024)\r\n"
        "#   s     : Cycle ADC sample time: 28 / 3 / 15 / 56 cycles @ 36 MHz\r\n"
        "#   x     : Cycle ADC mode: 1CH(PA0) -> 2CH_STRESS(PA1->PA0) -> 2CH_SIMUL(PA0,PA1)\r\n"
        "#   v     : Measure internal VREFINT to calibrate VDDA/VREF\r\n"
        "#   c / p : Single / periodic (500 ms) ADC capture & CSV summary\r\n"
        "#   w     : Capture and dump raw waveform CSV (for tools/analyze_wave.py)\r\n"
        "#   t / m : Single / periodic (500 ms) T8 comparator freq & duty on PA8(TIM1_CH1)\r\n"
        "#   y     : T8 unipolar hysteresis auto-sweep (PA4 DAC -> J804.1, PA8 <- J805.3)\r\n"
        "#   g     : Cycle PA4 DAC DC output: OFF(Hi-Z) / 0.50V / 1.65V / 2.50V\r\n"
        "#   l     : Live PA0(ADC1)->PA4(DAC_OUT1/J5.D1) passthrough for scope readout\r\n"
        "#   h     : Show this help & config\r\n"
        "seq,en,fs_hz,smp_cyc,mode,mean_code,mean_v,bip_est_v,vpp_v,rms_ac_v,std_lsb,clip_lo,clip_hi,chb_mean_v\r\n");
    print_config();
}

static void capture_and_report(uint8_t dump_raw)
{
    ft_timing_t timing = {0};
    size_t n_frames = 0U;
    const int rc = run_capture(&timing, &n_frames);
    if (rc != 0) {
        char err[96];
        snprintf(err, sizeof(err), "# CAPTURE_ERR rc=%d code=0x%08lX\r\n",
                 rc, (unsigned long)g_last_error);
        send_text(err);
        return;
    }

    const size_t stride = (g_cap_mode == CAPTURE_1CH) ? 1U : 2U;
    const size_t pa0_off = (g_cap_mode == CAPTURE_2CH_STRESS) ? 1U : 0U;
    const size_t pa1_off = (g_cap_mode == CAPTURE_2CH_STRESS) ? 0U : 1U;
    const uint16_t *valid = capture_buf + (FT_GUARD_SAMPLES * stride);

    const ft_stats_t s_a = ft_compute_stats(valid, n_frames, stride, pa0_off, g_vref_v);
    ft_stats_t s_b = {0};
    ft_dual_relation_t dual = {0};
    if (g_cap_mode != CAPTURE_1CH) {
        s_b = ft_compute_stats(valid, n_frames, stride, pa1_off, g_vref_v);
    }
    if (g_cap_mode == CAPTURE_2CH_SIMUL) {
        dual = ft_compute_dual_relation(valid, n_frames, stride, pa0_off, pa1_off,
                                        (float)timing.actual_fs_hz, g_vref_v,
                                        fft_scratch_re, fft_scratch_im);
    }

    g_last_stats = s_a;
    g_last_chb_stats = s_b;
    g_last_dual = dual;
    __DMB();
    ++g_capture_seq;

    char line[256];
    snprintf(line, sizeof(line),
             "%lu,%lu,%lu,%lu,%s,%.2f,%.4f,%+.4f,%.4f,%.5f,%.2f,%lu,%lu,%.4f\r\n",
             (unsigned long)g_capture_seq,
             (unsigned long)g_en_state,
             (unsigned long)timing.actual_fs_hz,
             (unsigned long)SMP_OPTIONS[g_smp_idx].cycles,
             cap_mode_tag(g_cap_mode),
             (double)s_a.mean_code,
             (double)s_a.mean_v,
             (double)s_a.bip_est_v,
             (double)s_a.vpp_v,
             (double)s_a.rms_ac_v,
             (double)s_a.std_lsb,
             (unsigned long)s_a.clip_lo,
             (unsigned long)s_a.clip_hi,
             (double)((g_cap_mode != CAPTURE_1CH) ? s_b.mean_v : 0.0f));
    send_text(line);

    if (g_cap_mode == CAPTURE_2CH_SIMUL) {
        snprintf(line, sizeof(line),
                 "# CHB(PA1) mean=%.4fV bip_est=%+.4fV vpp=%.4fV rms_ac=%.5fV clip=%lu/%lu\r\n",
                 (double)s_b.mean_v, (double)s_b.bip_est_v, (double)s_b.vpp_v,
                 (double)s_b.rms_ac_v, (unsigned long)s_b.clip_lo, (unsigned long)s_b.clip_hi);
        send_text(line);
        if (dual.valid != 0U) {
            snprintf(line, sizeof(line),
                     "# DUAL tone=%.1fHz A=%.4fVpk B=%.4fVpk gain(A/B)=%+.3fdB phase(A-B)=%+.2fdeg\r\n",
                     (double)dual.tone_freq_hz, (double)dual.amp_a_vpk, (double)dual.amp_b_vpk,
                     (double)dual.gain_a_over_b_db, (double)dual.phase_a_minus_b_deg);
        } else {
            snprintf(line, sizeof(line),
                     "# DUAL tone=%.1fHz A=%.4fVpk B=%.4fVpk (AC amplitude too small for ratio/phase)\r\n",
                     (double)dual.tone_freq_hz, (double)dual.amp_a_vpk, (double)dual.amp_b_vpk);
        }
        send_text(line);
    }

    if (dump_raw != 0U) {
        snprintf(line, sizeof(line),
                 "# WAVE_BEGIN seq=%lu fs_hz=%lu smp_cyc=%lu mode=%s vref=%.4f n=%u\r\n",
                 (unsigned long)g_capture_seq,
                 (unsigned long)timing.actual_fs_hz,
                 (unsigned long)SMP_OPTIONS[g_smp_idx].cycles,
                 cap_mode_tag(g_cap_mode),
                 (double)g_vref_v,
                 (unsigned)n_frames);
        send_text(line);
        for (size_t i = 0U; i < n_frames; ++i) {
            if (g_cap_mode != CAPTURE_1CH) {
                snprintf(line, sizeof(line), "%u,%u,%u\r\n",
                         (unsigned)i,
                         (unsigned)(valid[i * 2U + pa0_off] & 0x0FFFU),
                         (unsigned)(valid[i * 2U + pa1_off] & 0x0FFFU));
            } else {
                snprintf(line, sizeof(line), "%u,%u\r\n",
                         (unsigned)i,
                         (unsigned)(valid[i] & 0x0FFFU));
            }
            send_text(line);
        }
        send_text("# WAVE_END\r\n");
    }
}

int main(void)
{
    check(HAL_Init(), 1U);
    clock_init();
    dwt_init();
    peripherals_init();

    /* Boot with EN=0 and DAC=OFF (safe state) so user can verify wiring/leakage first. */
    set_en_safe(0U);
    print_help();

    uint32_t last_stream_ms = HAL_GetTick();
    for (;;) {
        uint8_t cmd = 0U;
        if (HAL_UART_Receive(&huart1, &cmd, 1U, 10U) == HAL_OK) {
            if (g_streaming != 0U && cmd != 'p' && cmd != 'P') {
                g_streaming = 0U;
                send_text("# STREAM_OFF\r\n");
            }
            if (g_cmp_streaming != 0U && cmd != 'm' && cmd != 'M') {
                g_cmp_streaming = 0U;
                send_text("# T8_MONITOR_OFF\r\n");
            }
            switch (cmd) {
            case 'e':
            case 'E':
                set_en_safe(1U);
                send_text("# EN=1 (PB0+PB1 HIGH after safe guard)\r\n");
                print_config();
                break;
            case 'd':
            case 'D':
                set_en_safe(0U);
                send_text("# EN=0 (PB0+PB1 LOW, TMUX1511 isolated)\r\n");
                print_config();
                break;
            case '1':
                g_preset_idx = 0U;
                print_config();
                break;
            case '2':
                g_preset_idx = 1U;
                print_config();
                break;
            case '3':
                g_preset_idx = 2U;
                print_config();
                break;
            case 's':
            case 'S':
                g_smp_idx = (g_smp_idx + 1U) % NUM_SMP;
                adc_configure_capture();
                print_config();
                break;
            case 'x':
            case 'X':
                g_cap_mode = (capture_mode_t)(((unsigned)g_cap_mode + 1U) % 3U);
                adc_configure_capture();
                print_config();
                break;
            case 'v':
            case 'V':
                measure_vrefint();
                break;
            case 'c':
            case 'C':
                capture_and_report(0U);
                break;
            case 'w':
            case 'W':
                capture_and_report(1U);
                break;
            case 'p':
            case 'P':
                g_streaming = g_streaming ? 0U : 1U;
                last_stream_ms = HAL_GetTick() - STREAM_INTERVAL_MS;
                send_text(g_streaming ? "# STREAM_ON\r\n" : "# STREAM_OFF\r\n");
                break;
            case 't':
            case 'T':
                measure_t8_comparator();
                break;
            case 'm':
            case 'M':
                g_cmp_streaming = g_cmp_streaming ? 0U : 1U;
                last_stream_ms = HAL_GetTick() - STREAM_INTERVAL_MS;
                send_text(g_cmp_streaming ? "# T8_MONITOR_ON\r\n" : "# T8_MONITOR_OFF\r\n");
                break;
            case 'y':
            case 'Y':
                sweep_t8_hysteresis();
                break;
            case 'g':
            case 'G':
                cycle_dac_test();
                break;
            case 'l':
            case 'L':
                run_dac_loopback();
                break;
            case 'h':
            case 'H':
            case '?':
                print_help();
                break;
            case '\r':
            case '\n':
                break;
            default:
                send_text("# Unknown key; press 'h' for help\r\n");
                break;
            }
        }

        if (g_streaming != 0U &&
            (uint32_t)(HAL_GetTick() - last_stream_ms) >= STREAM_INTERVAL_MS) {
            last_stream_ms = HAL_GetTick();
            capture_and_report(0U);
        } else if (g_cmp_streaming != 0U &&
                   (uint32_t)(HAL_GetTick() - last_stream_ms) >= STREAM_INTERVAL_MS) {
            last_stream_ms = HAL_GetTick();
            measure_t8_comparator();
        }
    }
}

void SysTick_Handler(void)
{
    HAL_IncTick();
}
