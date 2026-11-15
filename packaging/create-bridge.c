/* A dedicated unforwarded bridge; never operate on the host's docker0. */
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <net/if.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <linux/sockios.h>
#include <unistd.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>

static void fail(const char *message) { perror(message); exit(1); }
int main(void) {
    const char *name="fx-kit0";
    if (geteuid()!=0) { fputs("Root required\n",stderr); return 1; }
    if (if_nametoindex(name)) {
        if (access("/sys/class/net/fx-kit0/bridge", F_OK)) fail("Existing fx-kit0 is not a bridge");
        return 0;
    }
    int fd=socket(AF_INET,SOCK_DGRAM|SOCK_CLOEXEC,0);
    if (fd<0) fail("socket");
    if (ioctl(fd,SIOCBRADDBR,name)<0) fail("create fx-kit0");
    struct ifreq request={0};strncpy(request.ifr_name,name,IFNAMSIZ-1);
    struct sockaddr_in address={.sin_family=AF_INET};
    if (inet_pton(AF_INET,"192.0.2.1",&address.sin_addr)!=1) return 1;
    memcpy(&request.ifr_addr,&address,sizeof(address));
    if (ioctl(fd,SIOCSIFADDR,&request)<0) fail("bridge address");
    inet_pton(AF_INET,"255.255.255.252",&address.sin_addr);
    memcpy(&request.ifr_netmask,&address,sizeof(address));
    if (ioctl(fd,SIOCSIFNETMASK,&request)<0) fail("bridge netmask");
    if (ioctl(fd,SIOCGIFFLAGS,&request)<0) fail("bridge flags");
    request.ifr_flags|=IFF_UP;
    if (ioctl(fd,SIOCSIFFLAGS,&request)<0) fail("bridge up");
    close(fd);return 0;
}
