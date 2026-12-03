#include <jni.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "config.h"
#include "config_components.h"
#include "libavcodec/avcodec.h"
#include "libavformat/avformat.h"
#include "libavutil/log.h"
#include "libavutil/mem.h"
#include "libavutil/time.h"
#include "libswresample/swresample.h"

#if CONFIG_HTTPS_PROTOCOL && !CONFIG_MBEDTLS
#error HTTPS requires the audited mbedTLS backend
#endif

// JNI result codes: EOF, cancelled, bad argument/state, open failure, decode/I/O failure, timeout.
enum { END = -1, CANCELLED = -2, INVALID = -3, OPEN_FAILED = -4, READ_FAILED = -5, TIMEOUT = -6 };
enum { RATE = 48000, FRAME_BYTES = 4, MIN_INPUT_RATE = 8000, MAX_INPUT_SAMPLES = 8192 };
// Budget the largest permitted upsample plus room for the resampler's delay and rounding.
enum { MAX_PCM_FRAMES = MAX_INPUT_SAMPLES * RATE / MIN_INPUT_RATE + 1024 };

typedef struct {
    jlong id;
    int refs; // protected by handles_lock
    atomic_bool cancelled;
    pthread_mutex_t io_lock;
    int64_t deadline;
    AVFormatContext *fmt;
    AVIOContext *io;
    AVCodecContext *codec;
    AVFrame *frame;
    AVPacket *packet;
    SwrContext *swr;
    AVChannelLayout input_layout;
    int input_rate, input_format;
    int stream, started, ready, draining, terminal;
    int pending, offset;
    uint8_t *pcm;
    unsigned int pcm_capacity;
} Decoder;

static pthread_mutex_t handles_lock = PTHREAD_MUTEX_INITIALIZER;
static Decoder *handles[16];
static jlong next_id;
static jmethodID buffer_is_read_only;

static void clear_stream(Decoder *d)
{
    swr_free(&d->swr);
    av_channel_layout_uninit(&d->input_layout);
    av_packet_free(&d->packet);
    av_frame_free(&d->frame);
    avcodec_free_context(&d->codec);
    avformat_close_input(&d->fmt);
    avio_closep(&d->io);
    av_freep(&d->pcm);
    d->pcm_capacity = 0;
}

static void release(Decoder *d)
{
    pthread_mutex_lock(&handles_lock);
    int destroy = --d->refs == 0;
    pthread_mutex_unlock(&handles_lock);
    if (destroy) {
        clear_stream(d);
        pthread_mutex_destroy(&d->io_lock);
        free(d);
    }
}

static Decoder *lookup(jlong id, int remove)
{
    Decoder *d = NULL;
    if (id <= 0)
        return NULL;
    pthread_mutex_lock(&handles_lock);
    for (size_t i = 0; i < sizeof(handles) / sizeof(*handles); ++i) {
        if (handles[i] && handles[i]->id == id) {
            d = handles[i];
            if (remove)
                handles[i] = NULL; // transfer table reference to close
            else
                ++d->refs;
            break;
        }
    }
    pthread_mutex_unlock(&handles_lock);
    return d;
}

static int interrupt(void *opaque)
{
    Decoder *d = opaque;
    return atomic_load(&d->cancelled) || av_gettime_relative() >= d->deadline;
}

static int timed_out(const Decoder *d, int ret)
{
    return !atomic_load(&d->cancelled) &&
           (ret == AVERROR(ETIMEDOUT) || av_gettime_relative() >= d->deadline);
}

static int deny_nested_io(AVFormatContext *fmt, AVIOContext **io, const char *url,
                          int flags, AVDictionary **options)
{
    (void)fmt; (void)io; (void)url; (void)flags; (void)options;
    return AVERROR(EACCES);
}

static const char *protocol_policy(const char *url)
{
    if (*url == '/')
        return "file"; // app-private fixture path; network formats cannot open files
    for (const unsigned char *p = (const unsigned char *)url; *p; ++p)
        if (*p <= 0x20 || *p >= 0x7f || *p == '\\')
            return NULL;
    const char *authority = strstr(url, "://");
    if (!authority)
        return NULL;
    authority += 3;
    size_t authority_len = strcspn(authority, "/?#");
    if (!authority_len || authority_len > 127 || memchr(authority, '@', authority_len) ||
        memchr(authority, '%', authority_len))
        return NULL;
    if (!strncmp(url, "https://", 8))
        return CONFIG_HTTPS_PROTOCOL ? "https,tls,tcp" : NULL;
    if (!strncmp(url, "http://", 7))
        return "http,tcp";
    if (!strncmp(url, "mmst://", 7))
        return "mmst,tcp";
    if (!strncmp(url, "mmsh://", 7) && strlen(url) < 220)
        return "mmsh,http,tcp";
    return NULL;
}

static int open_stream(Decoder *d, const char *url, const char *ca)
{
    const char *protocols = protocol_policy(url);
    if (!protocols)
        return INVALID;
    int tls = !strncmp(url, "https://", 8);
    int http = tls || !strncmp(url, "http://", 7);
    if (tls && (!ca || ca[0] != '/'))
        return INVALID;

    AVIOInterruptCB cb = { interrupt, d };
    AVDictionary *opts = NULL;
    int ret = av_dict_set(&opts, "protocol_whitelist", protocols, 0);
    if (ret >= 0)
        ret = av_dict_set(&opts, "rw_timeout", "5000000", 0);
    if (ret >= 0 && http)
        ret = av_dict_set(&opts, "max_redirects", "0", 0);
    if (ret >= 0 && http)
        ret = av_dict_set(&opts, "seekable", "0", 0);
    if (ret >= 0 && http)
        ret = av_dict_set(&opts, "http_proxy", "", 0);
    if (ret >= 0 && tls)
        ret = av_dict_set(&opts, "tls_verify", "1", 0);
    if (ret >= 0 && tls)
        ret = av_dict_set(&opts, "ca_file", ca, 0);
    if (ret >= 0)
        ret = avio_open2(&d->io, url, AVIO_FLAG_READ, &cb, &opts);
    // Fail closed if a transport did not consume its security options.
    if (ret >= 0 && ((http && av_dict_get(opts, "max_redirects", NULL, 0)) ||
                     (tls && (av_dict_get(opts, "tls_verify", NULL, 0) ||
                              av_dict_get(opts, "ca_file", NULL, 0)))))
        ret = AVERROR_OPTION_NOT_FOUND;
    av_dict_free(&opts);
    if (ret < 0 || interrupt(d))
        return timed_out(d, ret) ? TIMEOUT : OPEN_FAILED;

    d->fmt = avformat_alloc_context();
    if (!d->fmt)
        return OPEN_FAILED;
    d->fmt->pb = d->io;
    d->fmt->flags |= AVFMT_FLAG_CUSTOM_IO;
    d->fmt->interrupt_callback = cb;
    d->fmt->io_open = deny_nested_io;
    d->fmt->format_probesize = 64 * 1024;
    d->fmt->probesize = 256 * 1024;
    d->fmt->max_analyze_duration = 1000000;
    d->fmt->max_probe_packets = 64;
    d->fmt->max_streams = 8;
    int fmt_ret = avformat_open_input(&d->fmt, url, NULL, NULL);
    if (fmt_ret >= 0)
        fmt_ret = avformat_find_stream_info(d->fmt, NULL);
    if (fmt_ret < 0)
        return timed_out(d, fmt_ret) ? TIMEOUT : OPEN_FAILED;

    const AVCodec *codec = NULL;
    d->stream = av_find_best_stream(d->fmt, AVMEDIA_TYPE_AUDIO, -1, -1, &codec, 0);
    if (d->stream < 0)
        return OPEN_FAILED;
    d->codec = avcodec_alloc_context3(codec);
    d->packet = av_packet_alloc();
    d->frame = av_frame_alloc();
    if (!d->codec || !d->packet || !d->frame ||
        avcodec_parameters_to_context(d->codec, d->fmt->streams[d->stream]->codecpar) < 0)
        return OPEN_FAILED;
    d->codec->thread_count = 1;
    d->codec->max_samples = MAX_INPUT_SAMPLES * 8;
    int codec_ret = avcodec_open2(d->codec, codec, NULL);
    if (codec_ret < 0 || interrupt(d))
        return timed_out(d, codec_ret) ? TIMEOUT : OPEN_FAILED;
    return 0;
}

static int convert(Decoder *d, AVFrame *frame)
{
    if (frame) {
        if (frame->sample_rate < MIN_INPUT_RATE || frame->sample_rate > 192000 ||
            frame->nb_samples < 0 || frame->nb_samples > MAX_INPUT_SAMPLES ||
            frame->ch_layout.nb_channels < 1 || frame->ch_layout.nb_channels > 8)
            return READ_FAILED;
        if (frame->ch_layout.order == AV_CHANNEL_ORDER_UNSPEC) {
            int channels = frame->ch_layout.nb_channels;
            av_channel_layout_uninit(&frame->ch_layout);
            av_channel_layout_default(&frame->ch_layout, channels);
        }
        if (!d->swr) {
            AVChannelLayout stereo = AV_CHANNEL_LAYOUT_STEREO;
            if (av_channel_layout_copy(&d->input_layout, &frame->ch_layout) < 0 ||
                swr_alloc_set_opts2(&d->swr, &stereo, AV_SAMPLE_FMT_S16, RATE,
                                    &d->input_layout, frame->format, frame->sample_rate,
                                    0, NULL) < 0 || swr_init(d->swr) < 0)
                return READ_FAILED;
            d->input_rate = frame->sample_rate;
            d->input_format = frame->format;
        } else if (frame->sample_rate != d->input_rate || frame->format != d->input_format ||
                   av_channel_layout_compare(&frame->ch_layout, &d->input_layout)) {
            // shortcut: start a new handle after an in-stream audio format change.
            return READ_FAILED;
        }
    } else if (!d->swr) {
        return 0;
    }
    int samples = frame ? frame->nb_samples : 0;
    int bound = swr_get_out_samples(d->swr, samples);
    if (bound < 0 || bound > MAX_PCM_FRAMES)
        return READ_FAILED;
    if (!bound)
        return 0;
    av_fast_malloc(&d->pcm, &d->pcm_capacity, bound * FRAME_BYTES);
    if (!d->pcm)
        return READ_FAILED;
    uint8_t *output[] = { d->pcm };
    int n = swr_convert(d->swr, output, bound,
                        frame ? (const uint8_t **)frame->extended_data : NULL, samples);
    return n < 0 ? READ_FAILED : n * FRAME_BYTES;
}

static int next_pcm(Decoder *d)
{
    while (!interrupt(d)) {
        int ret = avcodec_receive_frame(d->codec, d->frame);
        if (ret == 0) {
            ret = convert(d, d->frame);
            av_frame_unref(d->frame);
            if (ret)
                return ret;
            continue;
        }
        if (ret == AVERROR_EOF) {
            ret = convert(d, NULL);
            return ret ? ret : END;
        }
        if (ret != AVERROR(EAGAIN) || d->draining)
            return READ_FAILED;
        do {
            if (interrupt(d))
                return timed_out(d, 0) ? TIMEOUT : READ_FAILED;
            ret = av_read_frame(d->fmt, d->packet);
            if (ret < 0 || d->packet->stream_index == d->stream)
                break;
            av_packet_unref(d->packet);
        } while (1);
        if (ret == AVERROR_EOF) {
            d->draining = 1;
            ret = avcodec_send_packet(d->codec, NULL);
        } else if (ret >= 0) {
            ret = d->packet->size > 1024 * 1024 ? AVERROR_INVALIDDATA :
                  avcodec_send_packet(d->codec, d->packet);
        }
        av_packet_unref(d->packet);
        if (ret < 0)
            return timed_out(d, ret) ? TIMEOUT : READ_FAILED;
    }
    return timed_out(d, 0) ? TIMEOUT : READ_FAILED;
}

JNIEXPORT jint JNICALL JNI_OnLoad(JavaVM *vm, void *reserved)
{
    (void)reserved;
    JNIEnv *env;
    if ((*vm)->GetEnv(vm, (void **)&env, JNI_VERSION_1_6) != JNI_OK)
        return JNI_ERR;
    jclass buffer = (*env)->FindClass(env, "java/nio/ByteBuffer");
    if (!buffer)
        return JNI_ERR;
    buffer_is_read_only = (*env)->GetMethodID(env, buffer, "isReadOnly", "()Z");
    if (!buffer_is_read_only)
        return JNI_ERR;
    // FFmpeg is statically linked and hidden; neither URLs nor backend errors reach logcat.
    av_log_set_level(AV_LOG_QUIET);
    av_max_alloc(16 * 1024 * 1024);
    return JNI_VERSION_1_6;
}

JNIEXPORT jlong JNICALL Java_com_radiogolha_NativeDecoder_create(JNIEnv *env, jclass cls)
{
    (void)env; (void)cls;
    Decoder *d = calloc(1, sizeof(*d));
    if (!d)
        return 0;
    if (pthread_mutex_init(&d->io_lock, NULL) != 0) {
        free(d);
        return 0;
    }
    atomic_init(&d->cancelled, 0);
    d->refs = 1;
    jlong id = 0;
    pthread_mutex_lock(&handles_lock);
    for (size_t i = 0; i < sizeof(handles) / sizeof(*handles); ++i) {
        if (!handles[i] && next_id < INT64_MAX) {
            id = d->id = ++next_id;
            handles[i] = d;
            break;
        }
    }
    pthread_mutex_unlock(&handles_lock);
    if (!id)
        release(d);
    return id;
}

JNIEXPORT jint JNICALL Java_com_radiogolha_NativeDecoder_open(JNIEnv *env, jclass cls,
                                                             jlong id, jstring url, jstring ca)
{
    (void)cls;
    if (!url || (*env)->GetStringUTFLength(env, url) > 4096 ||
        (ca && (*env)->GetStringUTFLength(env, ca) > 4096))
        return INVALID;
    Decoder *d = lookup(id, 0);
    if (!d)
        return INVALID;
    pthread_mutex_lock(&d->io_lock);
    int ret = INVALID;
    if (!d->started && !atomic_load(&d->cancelled)) {
        d->started = 1;
        d->deadline = av_gettime_relative() + INT64_C(10000000);
        const char *url_text = (*env)->GetStringUTFChars(env, url, NULL);
        if (url_text) {
            const char *ca_text = ca ? (*env)->GetStringUTFChars(env, ca, NULL) : NULL;
            if (!ca || ca_text)
                ret = open_stream(d, url_text, ca_text);
            if (ca_text)
                (*env)->ReleaseStringUTFChars(env, ca, ca_text);
            (*env)->ReleaseStringUTFChars(env, url, url_text);
        }
        if (ret)
            clear_stream(d);
        else
            d->ready = 1;
    }
    if (atomic_load(&d->cancelled))
        ret = CANCELLED;
    pthread_mutex_unlock(&d->io_lock);
    release(d);
    return ret;
}

JNIEXPORT jint JNICALL Java_com_radiogolha_NativeDecoder_read(JNIEnv *env, jclass cls,
                                                             jlong id, jobject buffer)
{
    (void)cls;
    if (!buffer)
        return INVALID;
    jlong capacity = (*env)->GetDirectBufferCapacity(env, buffer);
    void *output = (*env)->GetDirectBufferAddress(env, buffer);
    if (!output || capacity < FRAME_BYTES || (*env)->CallBooleanMethod(env, buffer, buffer_is_read_only))
        return INVALID;
    if ((*env)->ExceptionCheck(env))
        return INVALID;
    Decoder *d = lookup(id, 0);
    if (!d)
        return INVALID;
    pthread_mutex_lock(&d->io_lock);
    int ret = INVALID;
    if (d->ready && !atomic_load(&d->cancelled)) {
        if (!d->pending && !d->terminal) {
            d->deadline = av_gettime_relative() + INT64_C(6000000);
            ret = next_pcm(d);
            d->offset = 0;
            if (ret < 0)
                d->terminal = ret;
            else
                d->pending = ret;
        }
        ret = d->terminal;
        if (!ret && !atomic_load(&d->cancelled)) {
            capacity -= capacity % FRAME_BYTES;
            ret = capacity < d->pending ? (int)capacity : d->pending;
            memcpy(output, (const uint8_t *)d->pcm + d->offset, (size_t)ret);
            d->offset += ret;
            d->pending -= ret;
        }
    }
    if (atomic_load(&d->cancelled))
        ret = CANCELLED;
    pthread_mutex_unlock(&d->io_lock);
    release(d);
    return ret;
}

JNIEXPORT void JNICALL Java_com_radiogolha_NativeDecoder_cancel(JNIEnv *env, jclass cls, jlong id)
{
    (void)env; (void)cls;
    Decoder *d = lookup(id, 0);
    if (d) {
        atomic_store(&d->cancelled, 1);
        release(d);
    }
}

JNIEXPORT void JNICALL Java_com_radiogolha_NativeDecoder_close(JNIEnv *env, jclass cls, jlong id)
{
    (void)env; (void)cls;
    Decoder *d = lookup(id, 1);
    if (d) {
        atomic_store(&d->cancelled, 1);
        release(d);
    }
}
