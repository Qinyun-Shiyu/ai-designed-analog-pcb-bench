#ifndef FILTER_TEST_DSP_H
#define FILTER_TEST_DSP_H

#include <stddef.h>
#include <stdint.h>

enum {
    FT_ADC_MAX_CODE = 4095U,
    FT_CLIP_LO_THRESH = 4U,
    FT_CLIP_HI_THRESH = 4091U,
    FT_MAX_SAMPLES = 2048U,
    FT_GUARD_SAMPLES = 4U,
    FT_TIMER_HZ = 144000000U,
    FT_ADCCLK_HZ = 36000000U
};

typedef enum {
    FT_CMP_SRC_NONE = 0,
    FT_CMP_SRC_PWM_IC = 1,
    FT_CMP_SRC_GATED = 2
} ft_cmp_src_t;

typedef struct {
    uint32_t period_ticks; /* TIM8 ARR = period_ticks - 1 */
    uint32_t actual_fs_hz;
    uint32_t min_period_ticks;
    uint8_t clamped;       /* 1 if target_fs_hz exceeded safe ADC conversion rate */
} ft_timing_t;

typedef struct {
    size_t count;
    float mean_code;
    float mean_v;
    float bip_est_v; /* Estimated BIP voltage: 0.5*vref - mean_v */
    uint16_t min_code;
    uint16_t max_code;
    float min_v;
    float max_v;
    float vpp_v;
    float rms_ac_v;
    float std_lsb;
    uint32_t clip_lo;
    uint32_t clip_hi;
} ft_stats_t;

/* Relative tone gain & signed phase between two simultaneously sampled channels:
 *   Ch A = samples[k * stride + offset_a]
 *   Ch B = samples[k * stride + offset_b]
 * Both channels are assumed to pass through inverting OUT_ADC stages (1.65 V - BIP),
 * so (-BIP_A) / (-BIP_B) = BIP_A / BIP_B directly (no sign inversion on gain or phase). */
typedef struct {
    uint8_t valid;
    float tone_freq_hz;
    float amp_a_vpk;
    float amp_b_vpk;
    float gain_a_over_b_db;  /* 20*log10(amp_a / amp_b) */
    float phase_a_minus_b_deg; /* Signed phase in (-180, +180] deg */
} ft_dual_relation_t;

typedef struct {
    uint8_t valid;
    uint8_t src;       /* ft_cmp_src_t */
    uint8_t duty_valid;
    uint8_t level;     /* Instantaneous GPIO level (0 or 1) */
    uint32_t gate_edges;
    float freq_hz;
    float period_us;
    float high_us;
    float duty_pct;
} ft_cmp_metrics_t;

typedef struct {
    uint8_t valid;
    uint8_t inverting; /* 1 if output went 1->0 on ramp up (expected for T8 TLV3501) */
    uint16_t up_code;
    uint16_t dn_code;
    float v_th_up_v;
    float v_th_dn_v;
    float v_center_v;
    float v_hyst_half_mv;
} ft_hyst_metrics_t;

/* Plan TIM8 period for requested sample rate without ADC overrun.
 * Guarantees at least (num_channels * (smp_cycles + 12) + 4) ADC clocks per trigger. */
ft_timing_t ft_plan_timing(uint32_t target_fs_hz, uint32_t smp_cycles,
                           uint32_t num_channels, uint32_t timer_hz,
                           uint32_t adc_hz);

/* Compute DC/AC statistics over interleaved 12-bit samples:
 * frame k reads samples[k * stride + offset] for k = 0 .. n_frames - 1. */
ft_stats_t ft_compute_stats(const uint16_t *samples, size_t n_frames,
                            size_t stride, size_t offset, float vref_v);

/* Estimate VDDA (in volts) from factory VREFINT calibration word and measured code.
 * Returns 0.0f if inputs are invalid. */
float ft_estimate_vdda(uint16_t vrefint_cal, float vrefint_mean_code);

/* Compute dominant tone frequency, amplitude ratio (A/B in dB), and signed phase
 * (A - B in degrees) over power-of-two n_frames (64 .. FT_MAX_SAMPLES).
 * Caller supplies scratch_re and scratch_im of length n_frames (no dynamic allocation). */
ft_dual_relation_t ft_compute_dual_relation(const uint16_t *samples,
                                            size_t n_frames,
                                            size_t stride,
                                            size_t offset_a,
                                            size_t offset_b,
                                            float fs_hz,
                                            float vref_v,
                                            float *scratch_re,
                                            float *scratch_im);

/* Select optimal 16-bit TIM1 prescaler (PSC) for PWM-Input mode given an estimated
 * input frequency so period counts land comfortably below 65535 without overflow. */
uint16_t ft_plan_ic_psc(float est_freq_hz, uint32_t timer_hz);

/* Combine gated pulse count and PWM-Input capture averages into comparator metrics. */
ft_cmp_metrics_t ft_compute_cmp_metrics(uint32_t gate_edges,
                                        uint32_t gate_cycles,
                                        uint16_t ic_psc,
                                        float ic_period_ticks,
                                        float ic_high_ticks,
                                        uint8_t ic_valid,
                                        uint8_t level,
                                        uint32_t timer_hz);

/* Compute T8 unipolar comparator threshold and hysteresis half-width from DAC codes. */
ft_hyst_metrics_t ft_compute_hyst_metrics(uint8_t found_up,
                                          uint16_t up_code,
                                          uint8_t up_fell,
                                          uint8_t found_dn,
                                          uint16_t dn_code,
                                          float vref_v);

#endif /* FILTER_TEST_DSP_H */
