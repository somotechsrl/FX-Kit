/* Restrict listening TCP and UDP sockets of a local audio engine to loopback.
 * JACK's Unix sockets and outbound connections are unaffected. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <string.h>
int bind(int fd,const struct sockaddr *address,socklen_t length) {
    static int (*original)(int,const struct sockaddr *,socklen_t);
    if (!original) original=dlsym(RTLD_NEXT,"bind");
    int kind=0;socklen_t size=sizeof(kind);
    if (getsockopt(fd,SOL_SOCKET,SO_TYPE,&kind,&size)==0 && (kind==SOCK_STREAM || kind==SOCK_DGRAM)) {
        if (address->sa_family==AF_INET && length>=sizeof(struct sockaddr_in)) {
            struct sockaddr_in local;memcpy(&local,address,sizeof(local));
            local.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
            return original(fd,(struct sockaddr *)&local,sizeof(local));
        }
        if (address->sa_family==AF_INET6 && length>=sizeof(struct sockaddr_in6)) {
            struct sockaddr_in6 local;memcpy(&local,address,sizeof(local));
            local.sin6_addr=in6addr_loopback;
            return original(fd,(struct sockaddr *)&local,sizeof(local));
        }
    }
    return original(fd,address,length);
}
