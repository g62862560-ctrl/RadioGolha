#include <assert.h>
#include "native-decoder.c"

static void check_resample(int rate, int samples, int expected)
{
    Decoder d = {0};
    AVFrame *frame = av_frame_alloc();
    assert(frame);
    frame->format = AV_SAMPLE_FMT_FLTP;
    frame->sample_rate = rate;
    frame->nb_samples = samples;
    av_channel_layout_default(&frame->ch_layout, 2);
    assert(av_frame_get_buffer(frame, 0) == 0);
    assert(av_samples_set_silence(frame->extended_data, 0, samples, 2,
                                  AV_SAMPLE_FMT_FLTP) == 0);

    int total = 0;
    for (int i = 0; i < 3; i++) {
        int bytes = convert(&d, frame);
        assert(bytes > 0 && bytes % FRAME_BYTES == 0);
        total += bytes / FRAME_BYTES;
    }
    int bytes = convert(&d, NULL);
    assert(bytes >= 0 && bytes % FRAME_BYTES == 0);
    assert(total + bytes / FRAME_BYTES == expected);
    assert(convert(&d, NULL) == 0);
    frame->nb_samples = MAX_INPUT_SAMPLES + 1;
    assert(convert(&d, frame) == READ_FAILED);

    av_frame_free(&frame);
    clear_stream(&d);
}

static void check_timeout_classification(void)
{
    Decoder d = {0};
    atomic_init(&d.cancelled, 0);
    d.deadline = av_gettime_relative() + INT64_C(60000000);
    assert(timed_out(&d, 0) == 0);
    assert(timed_out(&d, AVERROR(ETIMEDOUT)) == 1);

    d.deadline = av_gettime_relative() - 1;
    assert(timed_out(&d, 0) == 1);

    atomic_store(&d.cancelled, 1);
    assert(timed_out(&d, AVERROR(ETIMEDOUT)) == 0);
    assert(timed_out(&d, 0) == 0);
}

int main(void)
{
    check_resample(16000, 5632, 50688); // Observed Radio Golha WMA frame.
    check_resample(8000, 8192, 147456); // Maximum accepted upsampling ratio and frame size.
    check_resample(48000, 1024, 3072);
    check_timeout_classification();
    return 0;
}
