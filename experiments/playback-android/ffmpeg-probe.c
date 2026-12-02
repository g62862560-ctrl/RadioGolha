// Android-only bounded decode probe: JNI lab harness, not a radio service.
#include <jni.h>
#include <stdint.h>
#include <string.h>
#include <time.h>
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libswresample/swresample.h>

enum { RATE = 48000, CHANNELS = 2, CHUNK = 4096 };

static int interrupted(void *opaque) {
    const struct timespec *deadline = opaque;
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return now.tv_sec > deadline->tv_sec ||
           (now.tv_sec == deadline->tv_sec && now.tv_nsec >= deadline->tv_nsec);
}

JNIEXPORT jbyteArray JNICALL Java_example_radioprobe_Probe_decode(
    JNIEnv *env, jclass type, jstring input) {
    (void)type;
    const char *url = (*env)->GetStringUTFChars(env, input, NULL);
    if (!url) return NULL;
    AVFormatContext *fmt = NULL;
    AVCodecContext *codec = NULL;
    SwrContext *swr = NULL;
    AVPacket *pkt = NULL;
    AVFrame *frame = NULL;
    AVDictionary *opts = NULL;
    jbyteArray result = NULL;
    struct timespec deadline;
    int samples = 0;
    int16_t pcm[CHUNK * CHANNELS];
    const AVCodec *decoder = NULL;
    AVChannelLayout stereo = AV_CHANNEL_LAYOUT_STEREO;
    const char *protocols = NULL;
    if (!strncmp(url, "mmsh://", 7)) protocols = "mmsh,http,tcp";
    else if (!strncmp(url, "mmst://", 7)) protocols = "mmst,tcp";
    else if (!strncmp(url, "http://", 7)) protocols = "http,tcp";
    else if (url[0] == '/') protocols = "file";
    if (!protocols) goto cleanup;
    if (clock_gettime(CLOCK_MONOTONIC, &deadline)) goto cleanup;
    deadline.tv_sec += 12;
    if (!(fmt = avformat_alloc_context())) goto cleanup;
    fmt->interrupt_callback = (AVIOInterruptCB){ interrupted, &deadline };
    if (av_dict_set(&opts, "protocol_whitelist", protocols, 0) < 0 ||
        av_dict_set(&opts, "rw_timeout", "5000000", 0) < 0 ||
        avformat_open_input(&fmt, url, NULL, &opts) < 0 ||
        avformat_find_stream_info(fmt, NULL) < 0) goto cleanup;
    int stream = av_find_best_stream(fmt, AVMEDIA_TYPE_AUDIO, -1, -1, &decoder, 0);
    if (stream < 0 || !(codec = avcodec_alloc_context3(decoder)) ||
        avcodec_parameters_to_context(codec, fmt->streams[stream]->codecpar) < 0 ||
        avcodec_open2(codec, decoder, NULL) < 0 ||
        !(pkt = av_packet_alloc()) || !(frame = av_frame_alloc())) goto cleanup;
    jbyteArray audio = (*env)->NewByteArray(env, RATE * CHANNELS * sizeof(*pcm));
    if (!audio) goto cleanup;
    while (samples < RATE && !interrupted(&deadline) && av_read_frame(fmt, pkt) >= 0) {
        int sent = pkt->stream_index == stream ? avcodec_send_packet(codec, pkt) : -1;
        av_packet_unref(pkt);
        if (sent < 0) continue;
        while (samples < RATE && avcodec_receive_frame(codec, frame) >= 0) {
            if (!swr && (swr_alloc_set_opts2(&swr, &stereo, AV_SAMPLE_FMT_S16, RATE,
                                           &frame->ch_layout, frame->format,
                                           frame->sample_rate, 0, NULL) < 0 ||
                         swr_init(swr) < 0)) goto cleanup;
            uint8_t *out = (uint8_t *)pcm;
            int limit = RATE - samples < CHUNK ? RATE - samples : CHUNK;
            int got = swr_convert(swr, &out, limit,
                                  (const uint8_t **)frame->extended_data, frame->nb_samples);
            av_frame_unref(frame);
            if (got < 0) goto cleanup;
            (*env)->SetByteArrayRegion(env, audio, samples * CHANNELS * sizeof(*pcm),
                                       got * CHANNELS * sizeof(*pcm), (const jbyte *)pcm);
            if ((*env)->ExceptionCheck(env)) goto cleanup;
            samples += got;
        }
    }
    if (samples == RATE) result = audio;
cleanup:
    av_dict_free(&opts);
    av_packet_free(&pkt);
    av_frame_free(&frame);
    swr_free(&swr);
    avcodec_free_context(&codec);
    avformat_close_input(&fmt);
    (*env)->ReleaseStringUTFChars(env, input, url);
    return result;
}
