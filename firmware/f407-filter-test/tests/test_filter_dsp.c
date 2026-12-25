#include "filter_test_dsp.h"

#include <assert.h>
#include <math.h>
#include <stdio.h>

static int near_f(float a, float b, float tol)
{
    return fabsf(a - b) <= tol;
}

static void test_timing_planner(void)
{
    /* T1 preset: 100 kS/s @ 28 cycles, 1 ch -> exact period 1440 */
    ft_timing_t t1 = ft_plan_timing(100000U, 28U, 1U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t1.clamped == 0U);
    assert(t1.period_ticks == 1440U);
    assert(t1.actual_fs_hz == 100000U);

    /* T2 preset: 800 kS/s @ 28 cycles, 1 ch -> exact period 180 (min = 44*4 = 176) */
    ft_timing_t t2 = ft_plan_timing(800000U, 28U, 1U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t2.clamped == 0U);
    assert(t2.period_ticks == 180U);
    assert(t2.actual_fs_hz == 800000U);

    /* 800 kS/s @ 56 cycles, 1 ch -> must clamp safely (min = (68+4)*4 = 288 -> 500 kS/s) */
    ft_timing_t t_clamp1 = ft_plan_timing(800000U, 56U, 1U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t_clamp1.clamped == 1U);
    assert(t_clamp1.period_ticks == 288U);
    assert(t_clamp1.actual_fs_hz == 500000U);

    /* 800 kS/s @ 28 cycles, 2 ch -> must clamp safely (min = (2*40+4)*4 = 336 -> ~428.57 kS/s) */
    ft_timing_t t_clamp2 = ft_plan_timing(800000U, 28U, 2U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t_clamp2.clamped == 1U);
    assert(t_clamp2.period_ticks == 336U);
    assert(t_clamp2.actual_fs_hz == 428571U);

    /* 800 kS/s @ 3 cycles, 2 ch -> fits (min = (2*15+4)*4 = 136 <= 180) */
    ft_timing_t t_fast2 = ft_plan_timing(800000U, 3U, 2U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t_fast2.clamped == 0U);
    assert(t_fast2.period_ticks == 180U);
    assert(t_fast2.actual_fs_hz == 800000U);

    /* Invalid inputs -> period 0 */
    ft_timing_t t_bad = ft_plan_timing(0U, 28U, 1U, FT_TIMER_HZ, FT_ADCCLK_HZ);
    assert(t_bad.period_ticks == 0U);
}

static void test_stats_single_and_interleaved(void)
{
    /* Constant mid-scale DC: BIP = 0 V -> OUT_ADC = 1.65 V -> code ~2047.5 */
    uint16_t dc_buf[8] = {2047, 2048, 2047, 2048, 2047, 2048, 2047, 2048};
    ft_stats_t s_dc = ft_compute_stats(dc_buf, 8U, 1U, 0U, 3.300f);
    assert(s_dc.count == 8U);
    assert(near_f(s_dc.mean_code, 2047.5f, 1e-4f));
    assert(near_f(s_dc.mean_v, 1.650f, 1e-4f));
    assert(near_f(s_dc.bip_est_v, 0.0f, 1e-4f));
    assert(near_f(s_dc.std_lsb, 0.5f, 1e-4f));
    assert(s_dc.clip_lo == 0U && s_dc.clip_hi == 0U);

    /* Interleaved 2CH: PA1 (stress) = 0, PA0 (OUT_ADC) = +/- 1.0 Vpk sine around 1.65 V */
    uint16_t inter[2 * 64];
    const float vref = 3.300f;
    for (size_t i = 0U; i < 64U; ++i) {
        const double ang = 2.0 * 3.14159265358979323846 * (double)i / 64.0;
        const double v = 1.65 + 1.0 * sin(ang);
        const uint16_t code = (uint16_t)llround(v / (double)vref * 4095.0);
        inter[2U * i] = 0U;        /* PA1 = GND */
        inter[2U * i + 1U] = code; /* PA0 = sine */
    }
    ft_stats_t s_ac = ft_compute_stats(inter, 64U, 2U, 1U, vref);
    assert(near_f(s_ac.mean_v, 1.650f, 2e-3f));
    assert(near_f(s_ac.vpp_v, 2.000f, 3e-3f));
    assert(near_f(s_ac.rms_ac_v, 0.7071f, 2e-3f));

    ft_stats_t s_gnd = ft_compute_stats(inter, 64U, 2U, 0U, vref);
    assert(s_gnd.clip_lo == 64U);
    assert(near_f(s_gnd.mean_v, 0.0f, 1e-5f));
}

static void test_vrefint_estimate(void)
{
    assert(near_f(ft_estimate_vdda(1500U, 1500.0f), 3.300f, 1e-4f));
    assert(near_f(ft_estimate_vdda(1500U, 1515.1515f), 3.267f, 1e-3f));
    assert(ft_estimate_vdda(0U, 1500.0f) == 0.0f);
    assert(ft_estimate_vdda(1500U, 0.0f) == 0.0f);
}

static void test_dual_relation_gain_and_phase(void)
{
    static uint16_t buf[2 * 1024];
    static float re[1024];
    static float im[1024];
    const float fs = 100000.0f;
    const float vref = 3.300f;
    const double pi = 3.14159265358979323846;

    /* Case 1: Non-coherent tone 3333 Hz, A = 0.50 Vpk, B = 1.00 Vpk (-6.02 dB),
     * A lags B by 135 deg (phase A - B = -135 deg). Both inverted around 1.65 V. */
    const double f1 = 3333.0;
    const double phase_rad = -135.0 * pi / 180.0;
    for (size_t i = 0U; i < 1024U; ++i) {
        const double t = (double)i / (double)fs;
        const double bip_b = 1.00 * sin(2.0 * pi * f1 * t);
        const double bip_a = 0.50 * sin(2.0 * pi * f1 * t + phase_rad);
        const double va = 1.65 - bip_a;
        const double vb = 1.65 - bip_b;
        buf[2U * i] = (uint16_t)llround(va / (double)vref * 4095.0);
        buf[2U * i + 1U] = (uint16_t)llround(vb / (double)vref * 4095.0);
    }

    ft_dual_relation_t d1 = ft_compute_dual_relation(
        buf, 1024U, 2U, 0U, 1U, fs, vref, re, im);
    assert(d1.valid == 1U);
    assert(near_f(d1.tone_freq_hz, 3333.0f, 5.0f));
    assert(near_f(d1.amp_a_vpk, 0.50f, 5e-3f));
    assert(near_f(d1.amp_b_vpk, 1.00f, 5e-3f));
    assert(near_f(d1.gain_a_over_b_db, -6.0206f, 0.05f));
    assert(near_f(d1.phase_a_minus_b_deg, -135.0f, 0.5f));

    /* Case 2: Unity gain (0 dB), A leads B by +45 deg at 12500 Hz */
    const double f2 = 12500.0;
    const double phase2_rad = 45.0 * pi / 180.0;
    for (size_t i = 0U; i < 1024U; ++i) {
        const double t = (double)i / (double)fs;
        const double va = 1.65 - 0.80 * sin(2.0 * pi * f2 * t + phase2_rad);
        const double vb = 1.65 - 0.80 * sin(2.0 * pi * f2 * t);
        buf[2U * i] = (uint16_t)llround(va / (double)vref * 4095.0);
        buf[2U * i + 1U] = (uint16_t)llround(vb / (double)vref * 4095.0);
    }

    ft_dual_relation_t d2 = ft_compute_dual_relation(
        buf, 1024U, 2U, 0U, 1U, fs, vref, re, im);
    assert(d2.valid == 1U);
    assert(near_f(d2.tone_freq_hz, 12500.0f, 2.0f));
    assert(near_f(d2.gain_a_over_b_db, 0.0f, 0.05f));
    assert(near_f(d2.phase_a_minus_b_deg, 45.0f, 0.3f));

    /* Case 3: Pure DC -> invalid */
    for (size_t i = 0U; i < 1024U; ++i) {
        buf[2U * i] = 2048U;
        buf[2U * i + 1U] = 2048U;
    }
    ft_dual_relation_t d3 = ft_compute_dual_relation(
        buf, 1024U, 2U, 0U, 1U, fs, vref, re, im);
    assert(d3.valid == 0U);
}

static void test_t8_comparator_and_hysteresis(void)
{
    /* Auto-prescaler selection for TIM1 @ 144 MHz */
    assert(ft_plan_ic_psc(100000.0f, FT_TIMER_HZ) == 0U);
    assert(ft_plan_ic_psc(10000.0f, FT_TIMER_HZ) == 0U);
    assert(ft_plan_ic_psc(1000.0f, FT_TIMER_HZ) == 3U);   /* 36 MHz -> 36000 ticks */
    assert(ft_plan_ic_psc(100.0f, FT_TIMER_HZ) == 35U);   /* 4 MHz -> 40000 ticks */
    assert(ft_plan_ic_psc(10.0f, FT_TIMER_HZ) == 359U);   /* 400 kHz -> 40000 ticks */
    assert(ft_plan_ic_psc(0.0f, FT_TIMER_HZ) == 1439U);   /* 100 kHz slow fallback */

    /* Mid frequency (1 kHz, 25% duty) -> should prefer PWM_IC */
    ft_cmp_metrics_t c_mid = ft_compute_cmp_metrics(
        100U, 14400000U, 3U, 36000.0f, 9000.0f, 1U, 1U, FT_TIMER_HZ);
    assert(c_mid.valid == 1U);
    assert(c_mid.src == FT_CMP_SRC_PWM_IC);
    assert(c_mid.duty_valid == 1U);
    assert(near_f(c_mid.freq_hz, 1000.0f, 0.05f));
    assert(near_f(c_mid.period_us, 1000.0f, 0.05f));
    assert(near_f(c_mid.high_us, 250.0f, 0.05f));
    assert(near_f(c_mid.duty_pct, 25.0f, 0.05f));

    /* High frequency (500 kHz, 50% duty) -> should prefer GATED freq + IC duty */
    ft_cmp_metrics_t c_hi = ft_compute_cmp_metrics(
        50000U, 14400000U, 0U, 288.0f, 144.0f, 1U, 0U, FT_TIMER_HZ);
    assert(c_hi.valid == 1U);
    assert(c_hi.src == FT_CMP_SRC_GATED);
    assert(c_hi.duty_valid == 1U);
    assert(near_f(c_hi.freq_hz, 500000.0f, 1.0f));
    assert(near_f(c_hi.duty_pct, 50.0f, 0.1f));

    /* Very high frequency (5 MHz, no IC) -> GATED only, duty_valid=0 */
    ft_cmp_metrics_t c_vhf = ft_compute_cmp_metrics(
        500000U, 14400000U, 0U, 0.0f, 0.0f, 0U, 1U, FT_TIMER_HZ);
    assert(c_vhf.valid == 1U);
    assert(c_vhf.src == FT_CMP_SRC_GATED);
    assert(c_vhf.duty_valid == 0U);
    assert(near_f(c_vhf.freq_hz, 5000000.0f, 10.0f));

    /* No edges -> valid=0, static level preserved */
    ft_cmp_metrics_t c_none = ft_compute_cmp_metrics(
        0U, 14400000U, 1439U, 0.0f, 0.0f, 0U, 1U, FT_TIMER_HZ);
    assert(c_none.valid == 0U);
    assert(c_none.level == 1U);

    /* T8 unipolar inverting hysteresis: ~1.6835 V (code 2089) up, ~1.6185 V (code 2008) down */
    ft_hyst_metrics_t h = ft_compute_hyst_metrics(1U, 2089U, 1U, 1U, 2008U, 3.300f);
    assert(h.valid == 1U);
    assert(h.inverting == 1U);
    assert(near_f(h.v_th_up_v, 1.6834f, 1e-3f));
    assert(near_f(h.v_th_dn_v, 1.6182f, 1e-3f));
    assert(near_f(h.v_center_v, 1.6508f, 1e-3f));
    assert(near_f(h.v_hyst_half_mv, 32.64f, 0.2f));

    /* Missing transition -> invalid */
    ft_hyst_metrics_t h_bad = ft_compute_hyst_metrics(1U, 2089U, 1U, 0U, 0U, 3.300f);
    assert(h_bad.valid == 0U);
}

int main(void)
{
    test_timing_planner();
    test_stats_single_and_interleaved();
    test_vrefint_estimate();
    test_dual_relation_gain_and_phase();
    test_t8_comparator_and_hysteresis();
    printf("test_filter_dsp: ALL PASSED\n");
    return 0;
}
