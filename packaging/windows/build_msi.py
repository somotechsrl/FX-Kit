#!/usr/bin/env python3
"""Package the verified Windows payload in one offline MSI with explicit confirmation."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import uuid
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
NS='http://schemas.microsoft.com/wix/2006/wi'
ET.register_namespace('',NS)
UPGRADE=uuid.UUID('d2a805a9-5ae9-4029-9457-4363d6f1b145')


def add(parent,tag,**values):
    return ET.SubElement(parent,'{'+NS+'}'+tag,{key:str(value) for key,value in values.items()})


def identity(prefix,path):
    return prefix+hashlib.sha256(str(path).encode()).hexdigest()[:24]


def table(path,name,columns,types,keys,rows):
    content=['\t'.join(columns),'\t'.join(types),'\t'.join([name,*keys])]
    content+=['\t'.join(str(value) for value in row) for row in rows]
    path.write_text('\r\n'.join(content)+'\r\n',encoding='utf-8')


def installer_ui(msi,work):
    table(work/'Dialog.idt','Dialog',
          ['Dialog','HCentering','VCentering','Width','Height','Attributes','Title','Control_First','Control_Default','Control_Cancel'],
          ['s72','i2','i2','i2','i2','i4','L128','s50','S50','S50'],['Dialog'],
          [('ConfirmInstall',50,50,370,236,3,'FX-Kit per Windows 11 - Conferma','Install','Install','Cancel'),
           ('InstallProgress',50,50,370,100,1,'FX-Kit per Windows 11 - Avanzamento','Progress','',''),
           ('Complete',50,50,370,130,3,'FX-Kit per Windows 11','Finish','Finish','Finish')])
    table(work/'Control.idt','Control',
          ['Dialog_','Control','Type','X','Y','Width','Height','Attributes','Property','Text','Control_Next','Help'],
          ['s72','s50','s20','i2','i2','i2','i2','i4','S72','L0','S50','L50'],['Dialog_','Control'],
          [('ConfirmInstall','Heading','Text',15,15,340,25,3,'','Installare FX-Kit per Windows 11?','',''),
           ('ConfirmInstall','Details','Text',15,50,340,68,3,'','Include FX-Kit, JACK, SooperLooper e Carla. I dati personali restano nella cartella utente. Installa i plug-in di terze parti separatamente. La guida Plug-in audio è disponibile nel menu Start.','',''),
           ('ConfirmInstall','Destination','Text',15,120,340,25,3,'','Destinazione: [INSTALLDIR]','',''),
           ('ConfirmInstall','ToneLib','CheckBox',15,153,340,24,3,'INSTALLTONELIB','Scarica e avvia l\'installer ufficiale di ToneLib GFX','Install',''),
           ('ConfirmInstall','Install','PushButton',180,202,80,20,3,'','Installa','Cancel',''),
           ('ConfirmInstall','Cancel','PushButton',270,202,80,20,3,'','Annulla','ToneLib',''),
           ('InstallProgress','Message','Text',15,15,340,35,3,'','Operazione in corso. Attendi il completamento.','',''),
           ('InstallProgress','Progress','ProgressBar',15,58,340,14,3,'','','',''),
           ('Complete','Message','Text',15,15,340,70,3,'','Operazione completata. Premi Fine per chiudere.','',''),
           ('Complete','Finish','PushButton',270,95,80,20,3,'','Fine','Finish','')])
    table(work/'ControlEvent.idt','ControlEvent',
          ['Dialog_','Control_','Event','Argument','Condition','Ordering'],
          ['s72','s50','s50','s255','S255','I2'],['Dialog_','Control_','Event','Argument','Condition'],
          [('ConfirmInstall','Install','EndDialog','Return','1',1),
           ('ConfirmInstall','Cancel','EndDialog','Exit','1',1),
           ('Complete','Finish','DoAction','StartToneLibSetup','NOT Installed AND INSTALLTONELIB = "1"',1),
           ('Complete','Finish','EndDialog','Return','1',2)])
    table(work/'CheckBox.idt','CheckBox',['Property','Value'],['s72','l64'],['Property'],[('INSTALLTONELIB','1')])
    table(work/'EventMapping.idt','EventMapping',
          ['Dialog_','Control_','Event','Attribute'],['s72','s50','s50','s50'],
          ['Dialog_','Control_','Event'],
          [('InstallProgress','Progress','SetProgress','Progress')])
    for name in ('Dialog','Control','ControlEvent','CheckBox','EventMapping'):
        subprocess.run(['msibuild',str(msi),'-i',str(work/(name+'.idt'))],check=True)
    # Type 34 (executable with directory) plus the asynchronous, no-wait flags.
    command = '"[INSTALLDIR]fx-kit-launcher.exe" --install-tonelib'
    subprocess.run(['msibuild',str(msi),'-q',
                    "INSERT INTO `CustomAction` (`Action`, `Type`, `Source`, `Target`) "
                    f"VALUES ('StartToneLibSetup', 226, 'INSTALLDIR', '{command}')"],check=True)
    subprocess.run(['msibuild',str(msi),'-q',"INSERT INTO `InstallUISequence` (`Action`, `Condition`, `Sequence`) VALUES ('ConfirmInstall', 'NOT Installed', 1290)",
                    '-q',"INSERT INTO `InstallUISequence` (`Action`, `Sequence`) VALUES ('InstallProgress', 1295)",
                    '-q',"INSERT INTO `InstallUISequence` (`Action`, `Sequence`) VALUES ('Complete', -1)"],check=True)


def schedule_upgrade(msi):
    # Keep shared components in place until the new product has registered them.
    # wixl schedules RemoveExistingProducts before InstallInitialize by default.
    subprocess.run(['msibuild', str(msi),
                    '-q', "INSERT INTO `InstallExecuteSequence` (`Action`, `Sequence`) "
                          "VALUES ('InstallExecute', 6500)",
                    '-q', "UPDATE `InstallExecuteSequence` SET `Sequence` = 6550 "
                          "WHERE `Action` = 'RemoveExistingProducts'"], check=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--payload',type=Path,required=True)
    parser.add_argument('--version',default=(ROOT/'VERSION').read_text().strip())
    args=parser.parse_args();payload=args.payload.resolve()
    for name in ('launch.ps1','install-tonelib.ps1','fx-kit-launcher.exe','PLUG-IN.html','carla/libcarla_standalone2.dll',
                 'carla/control/Carla-Control.exe','carla/control/platforms/qwindows.dll','bin/fx-kit-engine.exe',
                 'bin/cygwin1.dll','bin/bash.exe','bin/sooperlooper.exe','bin/cyglo-7.dll',
                 'jack/jackd.exe','jack/jack-start.sh','jack/libjack64.dll','jack/jack/jack_portaudio.dll',
                 'jack/qjackctl/qjackctl.exe','runtime/web/index.html','runtime/locales/it.json',
                 'apps/tlzoom-kit/data/drums/manifest.json','licenses/sooperlooper-source.tar.gz',
                 'licenses/liblo.tar.gz','licenses/jack2-1.9.22.tar.gz','licenses/jack-client-close.patch','licenses/SOURCES.txt','licenses/Rust-crates.txt'):
        if not (payload/name).is_file():raise SystemExit('Payload incompleto: '+name)
    work=ROOT/'.cache-build/windows-rust/msi';work.mkdir(parents=True,exist_ok=True)
    dist=ROOT/'dist';dist.mkdir(exist_ok=True)
    msi=dist/f'fx-kit-bundle_{args.version}_windows11-x64.msi'
    wix=ET.Element('{'+NS+'}Wix')
    product=add(wix,'Product',Id=str(uuid.uuid5(UPGRADE,args.version+'-rust-windows')).upper(),Name='FX-Kit per Windows 11',
                Language=1040,Version=args.version,Manufacturer='Somotech',UpgradeCode=str(UPGRADE).upper())
    add(product,'Package',InstallerVersion=500,Compressed='yes',InstallScope='perMachine')
    add(product,'MajorUpgrade',DowngradeErrorMessage='È già installata una versione più recente di FX-Kit.')
    add(product,'Media',Id=1,Cabinet='fxkit.cab',EmbedCab='yes')
    add(product,'Icon',Id='FXKit.ico',SourceFile=str(ROOT/'assets/icons/fx-kit.ico'))
    add(product,'Property',Id='ARPPRODUCTICON',Value='FXKit.ico')
    add(product,'Property',Id='ARPNOMODIFY',Value=1)
    add(product,'Property',Id='INSTALLTONELIB',Value=1)
    target=add(product,'Directory',Id='TARGETDIR',Name='SourceDir')
    add(target,'Directory',Id='System64Folder')
    program=add(target,'Directory',Id='ProgramFiles64Folder')
    install=add(program,'Directory',Id='INSTALLDIR',Name='FX-Kit')
    directories={Path('.'):install};components=[]
    for file in sorted(payload.rglob('*')):
        if file.is_symlink():raise SystemExit('Symlink non supportato nel payload MSI: '+str(file))
        if not file.is_file():continue
        rel=file.relative_to(payload)
        for path in reversed(rel.parent.parents):
            if path not in directories:
                directories[path]=add(directories[path.parent],'Directory',Id=identity('d',path),Name=path.name)
        if rel.parent not in directories:
            directories[rel.parent]=add(directories[rel.parent.parent],'Directory',Id=identity('d',rel.parent),Name=rel.parent.name)
        ident=identity('c',rel);components.append(ident)
        component=add(directories[rel.parent],'Component',Id=ident,Guid=str(uuid.uuid5(UPGRADE,rel.as_posix())).upper(),Win64='yes')
        add(component,'File',Id=identity('f',rel),Source=str(file),Name=file.name,KeyPath='yes',DiskId=1)
    menu=add(add(target,'Directory',Id='ProgramMenuFolder'),'Directory',Id='AppMenu',Name='FX-Kit')
    component=add(menu,'Component',Id='Menu',Guid=str(uuid.uuid5(UPGRADE,'menu')).upper(),Win64='yes');components.append('Menu')
    add(component,'Shortcut',Id='Launch',Name='FX-Kit per Windows 11',Target='[INSTALLDIR]fx-kit-launcher.exe',
        WorkingDirectory='INSTALLDIR',Icon='FXKit.ico')
    add(component,'Shortcut',Id='Jack',Name='FX-Kit - Configura JACK',Target='[INSTALLDIR]fx-kit-launcher.exe',
        Arguments='--configure-audio',WorkingDirectory='INSTALLDIR',Icon='FXKit.ico')
    add(component,'Shortcut',Id='Guide',Name='FX-Kit - Leggimi Windows',Target='[INSTALLDIR]LEGGIMI.txt',WorkingDirectory='INSTALLDIR')
    add(component,'Shortcut',Id='PluginGuide',Name='FX-Kit - Plug-in audio',Target='[INSTALLDIR]PLUG-IN.html',WorkingDirectory='INSTALLDIR')
    add(component,'Shortcut',Id='Manual',Name='FX-Kit - Manuale',Target='[INSTALLDIR]docs\\manuale-fx-kit.pdf',WorkingDirectory='INSTALLDIR')
    add(component,'Shortcut',Id='ManualEn',Name='FX-Kit - Manual (English)',Target='[INSTALLDIR]docs\\fx-kit-manual-en.pdf',WorkingDirectory='INSTALLDIR')
    add(component,'RemoveFolder',Id='MenuRemove',On='uninstall')
    add(component,'RegistryValue',Root='HKLM',Key='Software\\Somotech\\FX-Kit',Name='Version',Type='string',Value=args.version,KeyPath='yes')
    feature=add(product,'Feature',Id='Complete',Title='FX-Kit completo',Level=1,Absent='disallow')
    for ident in components:add(feature,'ComponentRef',Id=ident)
    wxs=work/'bundle.wxs';ET.ElementTree(wix).write(wxs,encoding='utf-8',xml_declaration=True)
    candidate=work/msi.name
    subprocess.run(['wixl','-a','x64','-o',str(candidate),str(wxs)],check=True)
    schedule_upgrade(candidate)
    installer_ui(candidate,work)
    with candidate.open('rb') as binary:
        checksum=hashlib.file_digest(binary,'sha256').hexdigest()
    candidate.replace(msi)
    msi.with_suffix('.msi.sha256').write_text(checksum+'  '+msi.name+'\n')
    print(msi)


if __name__=='__main__':main()
