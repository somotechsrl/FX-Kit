// FX-Kit for macOS: starts the engine, opens the interface in the browser and
// stops the engine on quit. With arguments it runs the engine command line.
#import <AVFoundation/AVFoundation.h>
#import <Cocoa/Cocoa.h>
#include <signal.h>
#include <unistd.h>

static NSString *text(NSString *italian, NSString *english) {
    return [NSLocale.preferredLanguages.firstObject hasPrefix:@"it"] ? italian : english;
}
static NSString *resources(void) {
    return [NSBundle.mainBundle.resourcePath stringByAppendingPathComponent:@"fx-kit"];
}
static NSString *engine(void) {
    return [resources() stringByAppendingPathComponent:@"bin/fx-kit-engine"];
}
static NSString *support(void) {
    return [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/FX-Kit"];
}
static NSDictionary *environment(void) {
    NSMutableDictionary *values = [NSProcessInfo.processInfo.environment mutableCopy];
    NSString *root = resources();
    NSString *version = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleShortVersionString"];
    [values addEntriesFromDictionary:@{
        @"PATH" : [root stringByAppendingString:@"/bin:/usr/bin:/bin:/usr/sbin:/sbin"],
        @"DYLD_FALLBACK_LIBRARY_PATH" : [root stringByAppendingString:@"/lib:/usr/lib"],
        @"JACK_DRIVER_DIR" : [root stringByAppendingString:@"/lib/jack"],
        @"JACK_NO_START_SERVER" : @"1",
        @"XDG_RUNTIME_DIR" : [support() stringByAppendingString:@"/run"],
        @"FX_KIT_NAMESPACE" : @"fx-kit",
        @"FX_KIT_RESOURCE_ROOT" : root,
        @"FX_KIT_RUNTIME_VERSION" : version,
    }];
    return values;
}

@interface Application : NSObject <NSApplicationDelegate>
@property(strong) NSTask *task;
@property(strong) id activity;
@property BOOL quitting;
@end

@implementation Application
- (NSDictionary *)session {
    NSString *file = [support() stringByAppendingString:@"/run/fx-kit/web.json"];
    NSData *data = [NSData dataWithContentsOfFile:file];
    NSDictionary *session = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    pid_t pid = [session[@"pid"] intValue];
    return pid > 0 && kill(pid, 0) == 0 ? session : nil;
}
- (void)openInterface {
    NSDictionary *session = self.session;
    if (!session) return;
    NSString *address = [NSString stringWithFormat:@"%@/#%@", session[@"origin"], session[@"token"]];
    [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:address]];
}
- (void)fail:(NSString *)reason {
    NSAlert *alert = [NSAlert new];
    alert.messageText = text(@"FX-Kit non si è avviato", @"FX-Kit did not start");
    alert.informativeText = reason;
    [NSApp activateIgnoringOtherApps:YES];
    [alert runModal];
    [NSApp terminate:nil];
}
- (void)waitForSession:(NSDate *)deadline {
    if (self.quitting) return;
    if ([self.session[@"pid"] intValue] == self.task.processIdentifier) {
        [self openInterface];
    } else if (deadline.timeIntervalSinceNow < 0) {
        [self fail:text(@"Il motore non risponde.", @"The engine does not answer.")];
    } else {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 4), dispatch_get_main_queue(), ^{
            [self waitForSession:deadline];
        });
    }
}
- (void)start {
    if (self.session) { // An engine left running is used again.
        [self openInterface];
        return;
    }
    NSString *run = [support() stringByAppendingString:@"/run"];
    NSString *log = [run stringByAppendingString:@"/engine.log"];
    [NSFileManager.defaultManager createDirectoryAtPath:run withIntermediateDirectories:YES attributes:nil error:nil];
    [NSFileManager.defaultManager createFileAtPath:log contents:nil attributes:nil];
    NSFileHandle *output = [NSFileHandle fileHandleForWritingAtPath:log];
    self.task = [NSTask new];
    self.task.executableURL = [NSURL fileURLWithPath:engine()];
    self.task.arguments = @[ @"web", @"--start-jack" ];
    self.task.environment = environment();
    self.task.standardInput = NSFileHandle.fileHandleWithNullDevice;
    self.task.standardOutput = output;
    self.task.standardError = output;
    __weak Application *weak = self;
    self.task.terminationHandler = ^(NSTask *task) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (weak.quitting) return;
            if (task.terminationStatus == 0) {
                [NSApp terminate:nil];
                return;
            }
            NSString *lines = [NSString stringWithContentsOfFile:log encoding:NSUTF8StringEncoding error:nil];
            NSUInteger from = lines.length > 600 ? lines.length - 600 : 0;
            [weak fail:[NSString stringWithFormat:@"%@\n\n%@", log, [lines substringFromIndex:from] ?: @""]];
        });
    };
    NSError *error = nil;
    if (![self.task launchAndReturnError:&error]) {
        self.task = nil;
        [self fail:error.localizedDescription];
        return;
    }
    [self waitForSession:[NSDate dateWithTimeIntervalSinceNow:60]];
}
- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    // Audio runs with the windows closed: no App Nap. The Mac stays awake: with
    // the display asleep CoreAudio does not start, and the stage view goes dark.
    self.activity = [NSProcessInfo.processInfo
        beginActivityWithOptions:NSActivityUserInitiated | NSActivityIdleDisplaySleepDisabled | NSActivityLatencyCritical
                          reason:@"Audio"];
    // Asked here so that macOS names FX-Kit; JACK then reads the inputs.
    [AVCaptureDevice requestAccessForMediaType:AVMediaTypeAudio
                             completionHandler:^(BOOL granted) {
                                 dispatch_async(dispatch_get_main_queue(), ^{ [self start]; });
                             }];
}
- (BOOL)applicationShouldHandleReopen:(NSApplication *)application hasVisibleWindows:(BOOL)visible {
    [self openInterface];
    return NO;
}
- (NSMenu *)applicationDockMenu:(NSApplication *)application {
    NSMenu *menu = [NSMenu new];
    [menu addItemWithTitle:text(@"Apri l’interfaccia", @"Open the interface") action:@selector(openInterface) keyEquivalent:@""].target = self;
    return menu;
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)application {
    self.quitting = YES;
    if (!self.task.running) return NSTerminateNow;
    [self.task terminate]; // SIGTERM: the engine saves the session and closes JACK.
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        for (int i = 0; i < 300 && self.task.running; i++) usleep(100000);
        if (self.task.running) kill(self.task.processIdentifier, SIGKILL);
        dispatch_async(dispatch_get_main_queue(), ^{ [NSApp replyToApplicationShouldTerminate:YES]; });
    });
    return NSTerminateLater;
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc > 1) {
            NSDictionary *values = environment();
            for (NSString *key in values) setenv(key.UTF8String, [values[key] UTF8String], 1);
            [NSFileManager.defaultManager createDirectoryAtPath:values[@"XDG_RUNTIME_DIR"]
                                    withIntermediateDirectories:YES attributes:nil error:nil];
            argv[0] = (char *)engine().fileSystemRepresentation;
            execv(argv[0], argv);
            perror("FX-Kit");
            return 1;
        }
        NSApplication *application = NSApplication.sharedApplication;
        static Application *delegate;
        delegate = [Application new];
        application.delegate = delegate;
        application.activationPolicy = NSApplicationActivationPolicyRegular;
        NSMenu *bar = [NSMenu new], *menu = [NSMenu new];
        [bar addItemWithTitle:@"FX-Kit" action:nil keyEquivalent:@""].submenu = menu;
        [menu addItemWithTitle:text(@"Apri l’interfaccia", @"Open the interface") action:@selector(openInterface) keyEquivalent:@"o"].target = delegate;
        [menu addItem:NSMenuItem.separatorItem];
        [menu addItemWithTitle:text(@"Esci da FX-Kit", @"Quit FX-Kit") action:@selector(terminate:) keyEquivalent:@"q"];
        application.mainMenu = bar;
        [application run];
    }
    return 0;
}
