#include "filter_test_dsp.h"

#include <math.h>

#define FT_PI 3.14159265358979323846
#define FT_TWO_PI (2.0 * FT_PI)

ft_timing_t ft_plan_timing(uint32_t target_fs_hz, uint32_t smp_cycles,
                           uint32_t num_channels, uint32_t timer_hz,
                           uint32_t adc_hz)
{
    ft_timing_t out = {0};
    if (target_fs_hz == 0U || num_channels == 0U || timer_hz == 0U ||
        adc_hz == 0U || timer_hz < adc_hz) {
        return out;
    }

    /* 12-bit SAR conversion = smp_cycles + 12 ADCCLK cycles per channel;
     * add 4 ADCCLK cycles margin for trigger sync and DMA latency. */
    const uint32_t timer_per_adc = (timer_hz + adc_hz - 1U) / adc_hz;
    const uint32_t adc_cycles_seq = num_channels * (smp_cycles + 12U) + 4U;
    uint32_t min_period = adc_cycles_seq * timer_per_adc;
    if (min_period < 2U) {
        min_period = 2U;
    }

    uint32_t period = (timer_hz + (target_fs_hz / 2U)) / target_fs_hz;
    if (period < min_period) {
        period = min_period;
        out.clamped = 1U;
    }
    if (period > 65536U) {
        period = 65536U;
        out.clamped = 1U;
    }

    out.period_ticks = period;
    out.min_period_ticks = min_period;
    out.actual_fs_hz = (timer_hz + (period / 2U)) / period;
    return out;
}

ft_stats_t ft_compute_stats(const uint16_t *samples, size_t n_frames,
                            size_t stride, size_t offset, float vref_v)
{
    ft_stats_t s = {0};
    if (samples == NULL || n_frames == 0U || stride == 0U || offset >= stride) {
        return s;
    }

    const float scale = vref_v / (float)FT_ADC_MAX_CODE;
    double sum = 0.0;
    uint16_t min_c = FT_ADC_MAX_CODE;
    uint16_t max_c = 0U;
    uint32_t clip_lo = 0U;
    uint32_t clip_hi = 0U;

    for (size_t i = 0U; i < n_frames; ++i) {
        const uint16_t code = (uint16_t)(samples[i * stride + offset] & 0x0FFFU);
        sum += (double)code;
        if (code < min_c) {
            min_c = code;
        }
        if (code > max_c) {
            max_c = code;
        }
        if (code <= FT_CLIP_LO_THRESH) {
            ++clip_lo;
        }
        if (code >= FT_CLIP_HI_THRESH) {
            ++clip_hi;
        }
    }

    const double mean = sum / (double)n_frames;
    double sum_sq = 0.0;
    for (size_t i = 0U; i < n_frames; ++i) {
        const uint16_t code = (uint16_t)(samples[i * stride + offset] & 0x0FFFU);
        const double diff = (double)code - mean;
        sum_sq += diff * diff;
    }
    const double std_code = sqrt(sum_sq / (double)n_frames);

    s.count = n_frames;
    s.mean_code = (float)mean;
    s.mean_v = (float)(mean * (double)scale);
    s.bip_est_v = 0.5f * vref_v - s.mean_v;
    s.min_code = min_c;
    s.max_code = max_c;
    s.min_v = (float)min_c * scale;
    s.max_v = (float)max_c * scale;
    s.vpp_v = (float)(max_c - min_c) * scale;
    s.rms_ac_v = (float)(std_code * (double)scale);
    s.std_lsb = (float)std_code;
    s.clip_lo = clip_lo;
    s.clip_hi = clip_hi;
    return s;
}

float ft_estimate_vdda(uint16_t vrefint_cal, float vrefint_mean_code)
{
    if (vrefint_cal == 0U || vrefint_mean_code <= 1.0f) {
        return 0.0f;
    }
    return 3.300f * (float)vrefint_cal / vrefint_mean_code;
}

static void fft_radix2_inplace(float *re, float *im, size_t n)
{
    for (size_t i = 1U, j = 0U; i < n; ++i) {
        size_t bit = n >> 1U;
        while ((j & bit) != 0U) {
            j ^= bit;
            bit >>= 1U;
        }
        j ^= bit;
        if (i < j) {
            const float tr = re[i];
            re[i] = re[j];
            re[j] = tr;
            const float ti = im[i];
            im[i] = im[j];
            im[j] = ti;
        }
    }

    for (size_t len = 2U; len <= n; len <<= 1U) {
        const size_t half = len >> 1U;
        const double ang_step = -FT_TWO_PI / (double)len;
        const float wr_step = (float)cos(ang_step);
        const float wi_step = (float)sin(ang_step);

        for (size_t start = 0U; start < n; start += len) {
            float wr = 1.0f;
            float wi = 0.0f;
            for (size_t k = 0U; k < half; ++k) {
                const size_t u_idx = start + k;
                const size_t v_idx = u_idx + half;
                const float vr = re[v_idx] * wr - im[v_idx] * wi;
                const float vi = re[v_idx] * wi + im[v_idx] * wr;
                re[v_idx] = re[u_idx] - vr;
                im[v_idx] = im[u_idx] - vi;
                re[u_idx] += vr;
                im[u_idx] += vi;

                const float next_wr = wr * wr_step - wi * wi_step;
                wi = wr * wi_step + wi * wr_step;
                wr = next_wr;
            }
        }
    }
}

ft_dual_relation_t ft_compute_dual_relation(const uint16_t *samples,
                                            size_t n_frames,
                                            size_t stride,
                                            size_t offset_a,
                                            size_t offset_b,
                                            float fs_hz,
                                            float vref_v,
                                            float *scratch_re,
                                            float *scratch_im)
{
    ft_dual_relation_t out = {0};
    if (samples == NULL || scratch_re == NULL || scratch_im == NULL ||
        n_frames < 64U || n_frames > FT_MAX_SAMPLES ||
        (n_frames & (n_frames - 1U)) != 0U ||
        stride < 2U || offset_a >= stride || offset_b >= stride ||
        fs_hz <= 0.0f || vref_v <= 0.0f) {
        return out;
    }

    const double scale = (double)vref_v / (double)FT_ADC_MAX_CODE;
    double sum_a = 0.0;
    double sum_b = 0.0;
    for (size_t i = 0U; i < n_frames; ++i) {
        sum_a += (double)(samples[i * stride + offset_a] & 0x0FFFU);
        sum_b += (double)(samples[i * stride + offset_b] & 0x0FFFU);
    }
    const double mean_a = sum_a / (double)n_frames;
    const double mean_b = sum_b / (double)n_frames;

    /* Run Hann-windowed FFT on reference channel B to locate dominant tone bin.
     * Fallback to channel A if B is near-zero. */
    double energy_a = 0.0;
    double energy_b = 0.0;
    for (size_t i = 0U; i < n_frames; ++i) {
        const double da = (double)(samples[i * stride + offset_a] & 0x0FFFU) - mean_a;
        const double db = (double)(samples[i * stride + offset_b] & 0x0FFFU) - mean_b;
        energy_a += da * da;
        energy_b += db * db;
    }
    const size_t ref_off = (energy_b >= energy_a) ? offset_b : offset_a;
    const double ref_mean = (energy_b >= energy_a) ? mean_b : mean_a;

    double win_sum = 0.0;
    for (size_t i = 0U; i < n_frames; ++i) {
        const double w = 0.5 * (1.0 - cos(FT_TWO_PI * (double)i / (double)n_frames));
        const double x = ((double)(samples[i * stride + ref_off] & 0x0FFFU) - ref_mean) * scale;
        scratch_re[i] = (float)(x * w);
        scratch_im[i] = 0.0f;
        win_sum += w;
    }

    fft_radix2_inplace(scratch_re, scratch_im, n_frames);

    const size_t half = n_frames >> 1U;
    size_t peak_bin = 2U;
    double peak_mag2 = 0.0;
    for (size_t k = 2U; k + 1U < half; ++k) {
        const double mr = (double)scratch_re[k];
        const double mi = (double)scratch_im[k];
        const double m2 = mr * mr + mi * mi;
        if (m2 > peak_mag2) {
            peak_mag2 = m2;
            peak_bin = k;
        }
    }

    if (peak_mag2 <= 1e-12) {
        return out;
    }

    /* Parabolic interpolation on log-magnitude around Hann peak for accurate fractional bin. */
    const double m0 = sqrt((double)scratch_re[peak_bin - 1U] * (double)scratch_re[peak_bin - 1U] +
                           (double)scratch_im[peak_bin - 1U] * (double)scratch_im[peak_bin - 1U]);
    const double m1 = sqrt(peak_mag2);
    const double m2 = sqrt((double)scratch_re[peak_bin + 1U] * (double)scratch_re[peak_bin + 1U] +
                           (double)scratch_im[peak_bin + 1U] * (double)scratch_im[peak_bin + 1U]);
    double delta = 0.0;
    if (m0 > 1e-12 && m1 > 1e-12 && m2 > 1e-12) {
        const double l0 = log(m0);
        const double l1 = log(m1);
        const double l2 = log(m2);
        const double denom = l0 - 2.0 * l1 + l2;
        if (fabs(denom) > 1e-12) {
            delta = 0.5 * (l0 - l2) / denom;
            if (delta > 0.5) {
                delta = 0.5;
            } else if (delta < -0.5) {
                delta = -0.5;
            }
        }
    }

    const double k_exact = (double)peak_bin + delta;
    const double omega = FT_TWO_PI * k_exact / (double)n_frames;

    /* Evaluate exact Hann-windowed phasors Z_A and Z_B at fractional bin k_exact. */
    double ar = 0.0, ai = 0.0;
    double br = 0.0, bi = 0.0;
    for (size_t i = 0U; i < n_frames; ++i) {
        const double w = 0.5 * (1.0 - cos(FT_TWO_PI * (double)i / (double)n_frames));
        const double xa = ((double)(samples[i * stride + offset_a] & 0x0FFFU) - mean_a) * scale * w;
        const double xb = ((double)(samples[i * stride + offset_b] & 0x0FFFU) - mean_b) * scale * w;
        const double ang = omega * (double)i;
        const double c = cos(ang);
        const double s = -sin(ang);
        ar += xa * c;
        ai += xa * s;
        br += xb * c;
        bi += xb * s;
    }

    const double mag_a = sqrt(ar * ar + ai * ai);
    const double mag_b = sqrt(br * br + bi * bi);
    const double amp_a = 2.0 * mag_a / win_sum;
    const double amp_b = 2.0 * mag_b / win_sum;

    out.tone_freq_hz = (float)(k_exact * (double)fs_hz / (double)n_frames);
    out.amp_a_vpk = (float)amp_a;
    out.amp_b_vpk = (float)amp_b;

    if (amp_a < 1e-3 || amp_b < 1e-3) {
        return out;
    }

    /* Z_A * conj(Z_B) = (ar*br + ai*bi) + j*(ai*br - ar*bi) */
    const double cross_re = ar * br + ai * bi;
    const double cross_im = ai * br - ar * bi;
    double phase_deg = atan2(cross_im, cross_re) * (180.0 / FT_PI);
    if (phase_deg <= -180.0) {
        phase_deg += 360.0;
    }

    out.valid = 1U;
    out.gain_a_over_b_db = (float)(20.0 * log10(amp_a / amp_b));
    out.phase_a_minus_b_deg = (float)phase_deg;
    return out;
}

uint16_t ft_plan_ic_psc(float est_freq_hz, uint32_t timer_hz)
{
    if (timer_hz == 0U || est_freq_hz <= 0.0f) {
        /* Fallback for very slow signals (<10 Hz): ~100 kHz tick (0.655 s max period). */
        const uint32_t slow_div = (timer_hz + 99999U) / 100000U;
        if (slow_div <= 1U) {
            return 0U;
        }
        return (slow_div > 65536U) ? 65535U : (uint16_t)(slow_div - 1U);
    }

    /* Target <= 40000 timer ticks per period so 16-bit ARR (65535) has >60% headroom. */
    const double req_div = ceil((double)timer_hz / (40000.0 * (double)est_freq_hz));
    if (req_div <= 1.0) {
        return 0U;
    }
    if (req_div >= 65536.0) {
        return 65535U;
    }
    return (uint16_t)(req_div - 1.0);
}

ft_cmp_metrics_t ft_compute_cmp_metrics(uint32_t gate_edges,
                                        uint32_t gate_cycles,
                                        uint16_t ic_psc,
                                        float ic_period_ticks,
                                        float ic_high_ticks,
                                        uint8_t ic_valid,
                                        uint8_t level,
                                        uint32_t timer_hz)
{
    ft_cmp_metrics_t m = {0};
    m.level = level ? 1U : 0U;
    m.gate_edges = gate_edges;

    if (timer_hz == 0U) {
        return m;
    }

    double f_gate = 0.0;
    if (gate_edges > 0U && gate_cycles > 0U) {
        f_gate = (double)gate_edges * (double)timer_hz / (double)gate_cycles;
    }

    double f_ic = 0.0;
    double period_us = 0.0;
    double high_us = 0.0;
    double duty_pct = 0.0;
    uint8_t has_ic = 0U;
    if (ic_valid != 0U && ic_period_ticks > 0.0f && ic_high_ticks >= 0.0f &&
        ic_high_ticks <= ic_period_ticks) {
        const double tick_hz = (double)timer_hz / (double)((uint32_t)ic_psc + 1U);
        f_ic = tick_hz / (double)ic_period_ticks;
        period_us = 1e6 * (double)ic_period_ticks / tick_hz;
        high_us = 1e6 * (double)ic_high_ticks / tick_hz;
        duty_pct = 100.0 * (double)ic_high_ticks / (double)ic_period_ticks;
        has_ic = 1U;
    }

    /* Above 100 kHz, 100 ms gated count has better frequency resolution (<=10 Hz)
     * than 16-bit PWM-Input; below 100 kHz, reciprocal PWM-Input is much finer. */
    if (f_gate >= 100000.0) {
        m.valid = 1U;
        m.src = (uint8_t)FT_CMP_SRC_GATED;
        m.freq_hz = (float)f_gate;
        m.period_us = (float)(1e6 / f_gate);
        if (has_ic != 0U && ic_period_ticks >= 20.0f) {
            m.duty_valid = 1U;
            m.duty_pct = (float)duty_pct;
            m.high_us = (float)((double)m.period_us * (duty_pct / 100.0));
        }
    } else if (has_ic != 0U) {
        m.valid = 1U;
        m.src = (uint8_t)FT_CMP_SRC_PWM_IC;
        m.freq_hz = (float)f_ic;
        m.period_us = (float)period_us;
        m.high_us = (float)high_us;
        m.duty_pct = (float)duty_pct;
        m.duty_valid = 1U;
    } else if (f_gate > 0.0) {
        m.valid = 1U;
        m.src = (uint8_t)FT_CMP_SRC_GATED;
        m.freq_hz = (float)f_gate;
        m.period_us = (float)(1e6 / f_gate);
    }

    return m;
}

ft_hyst_metrics_t ft_compute_hyst_metrics(uint8_t found_up,
                                          uint16_t up_code,
                                          uint8_t up_fell,
                                          uint8_t found_dn,
                                          uint16_t dn_code,
                                          float vref_v)
{
    ft_hyst_metrics_t h = {0};
    if (found_up == 0U || found_dn == 0U || vref_v <= 0.0f) {
        return h;
    }

    const float scale = vref_v / (float)FT_ADC_MAX_CODE;
    h.valid = 1U;
    h.inverting = up_fell ? 1U : 0U;
    h.up_code = up_code;
    h.dn_code = dn_code;
    h.v_th_up_v = (float)up_code * scale;
    h.v_th_dn_v = (float)dn_code * scale;
    h.v_center_v = 0.5f * (h.v_th_up_v + h.v_th_dn_v);
    h.v_hyst_half_mv = 500.0f * fabsf(h.v_th_up_v - h.v_th_dn_v);
    return h;
}
