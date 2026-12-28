/*
 * caam_unwrap - unwrap a Sonos MDP3 model key with the on-device CAAM.
 *
 * Reads the raw CAAM-wrapped model-key blob (the bytes after the 12-byte
 * 0xF4CCC68D field header) from stdin, asks /dev/caamkeys to decrypt it with
 * the "model" key modifier, and writes the DER private key to stdout.
 *
 * Prerequisites on the device:
 *   - Linux, architecture armv7 or aarch64
 *   - root (or access to /dev/caamkeys)
 *   - /dev/caamkeys is the Sonos caamkeys driver (CAAMKEYS_IOCTL_ENC_DEC)
 *   - the blob is from the same unit (CAAM blobs are bound to the SoC OTPMK)
 *   - this helper can actually be executed (the stock Sonos exec gate blocks
 *     execution from writable mounts unless an unlock/EXEC flag is enabled)
 *
 * Build:
 *   armv7:
 *     clang --target=armv7-linux-gnueabihf -nostdlib -static -fuse-ld=lld \
 *       -O2 -fno-pic -fno-stack-protector -o caam_unwrap caam_unwrap.c
 *   aarch64:
 *     clang --target=aarch64-linux-gnu -nostdlib -static -fuse-ld=lld \
 *       -O2 -fno-pic -fno-stack-protector -o caam_unwrap caam_unwrap.c
 *
 * No libc is used; all syscalls are issued directly.
 */

typedef unsigned char u8;
typedef unsigned int u32;

#if defined(__aarch64__)
typedef unsigned long long u64;

struct caam_request {
    u64 in;
    u64 inlen;
    u64 out;
    u64 outlen;
    u8 op;
    char keymod[8];
};

static u64 out_length;

#define SYS_READ    63
#define SYS_WRITE   64
#define SYS_IOCTL   29
#define SYS_EXIT    93
#define SYS_OPENAT  56

#elif defined(__arm__)

struct caam_request {
    u32 in;
    u32 inlen;
    u32 out;
    u32 outlen;
    u8 op;
    u8 flag;
    char keymod[10];
};

static u32 out_length;

#define SYS_READ    3
#define SYS_WRITE   4
#define SYS_IOCTL   54
#define SYS_EXIT    1
#define SYS_OPEN    5

#else
#error "caam_unwrap supports armv7 and aarch64 Linux only"
#endif

#define KEY_MAGIC 0xF4CCC68D
#define IOCTL_ENC_DEC 0xC0006A01UL
#define BLOB_MAX 2036
#define OUT_MAX  2048

static u8 blob[BLOB_MAX + 64];
static u8 out[OUT_MAX];
static struct caam_request req;

static long syscall3(long number, long a, long b, long c)
{
#if defined(__aarch64__)
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x8 __asm__("x8") = number;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory");
    return x0;
#else
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = number;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
#endif
}

static void write_all(long fd, const u8 *data, long length)
{
    long done = 0;
    while (done < length) {
        long chunk = syscall3(SYS_WRITE, fd, (long)(data + done), length - done);
        if (chunk <= 0)
            break;
        done += chunk;
    }
}

static void fail(const char *message)
{
    long length = 0;
    while (message[length])
        length++;
    write_all(2, (const u8 *)message, length);
    syscall3(SYS_EXIT, 1, 0, 0);
    for (;;)
        ;
}

static long open_caamkeys(void)
{
#if defined(__aarch64__)
    /* openat(AT_FDCWD, "/dev/caamkeys", O_RDWR) */
    return syscall3(SYS_OPENAT, -100, (long)"/dev/caamkeys", 2);
#else
    return syscall3(SYS_OPEN, (long)"/dev/caamkeys", 2, 0);
#endif
}

void _start(void)
{
    long total = 0;
    long n;
    long fd;
    long rc;
    int i;

    while (total < (long)sizeof(blob)) {
        n = syscall3(SYS_READ, 0, (long)(blob + total), (long)sizeof(blob) - total);
        if (n <= 0)
            break;
        total += n;
    }
    if (total < 48 || total > BLOB_MAX)
        fail("caam_unwrap: stdin must be a 48..2036-byte wrapped model blob\n");

    for (i = 0; i < (int)sizeof(req); i++)
        ((u8 *)&req)[i] = 0;
    req.in = (unsigned long)blob;
    req.inlen = (unsigned long)total;
    req.out = (unsigned long)out;
    out_length = sizeof(out);
    req.outlen = (unsigned long)&out_length;
    req.op = 0; /* decrypt */
#if defined(__arm__)
    req.flag = 0;
#endif
    req.keymod[0] = 'm';
    req.keymod[1] = 'o';
    req.keymod[2] = 'd';
    req.keymod[3] = 'e';
    req.keymod[4] = 'l';

    fd = open_caamkeys();
    if (fd < 0)
        fail("caam_unwrap: cannot open /dev/caamkeys\n");
    rc = syscall3(SYS_IOCTL, fd, (long)IOCTL_ENC_DEC, (long)&req);
    if (rc != 0)
        fail("caam_unwrap: CAAMKEYS_IOCTL_ENC_DEC failed\n");
    if ((long)out_length != total - 48)
        fail("caam_unwrap: unexpected plaintext length\n");

    write_all(1, out, (long)out_length);
    syscall3(SYS_EXIT, 0, 0, 0);
    for (;;)
        ;
}
