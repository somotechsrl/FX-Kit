"""Verify native graph notifications with disposable JACK and private IPC."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import time
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
from output_engine import NativeGraphContext
from jack_graph import JackGraph

parser=argparse.ArgumentParser();parser.add_argument('--library',required=True);args=parser.parse_args()
os.environ['JACK_DEFAULT_SERVER']='fx-native-graph-qa'
jack=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy'],
                       stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
context=graph=None
try:
    for _ in range(50):
        if subprocess.run(['jack_lsp'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0:break
        time.sleep(.1)
    else:raise AssertionError('Private JACK not ready')
    with patch('output_engine.library_path',return_value=Path(args.library)),patch('jack_graph.native_jack_notifications',return_value=True):
        context=NativeGraphContext('FXKit_Native_Context_QA')
        graph=JackGraph('FXKit_Native_Graph_QA')
        assert context.alive and graph.alive
        assert graph.read()
        jack.terminate();jack.wait(timeout=8)
        for _ in range(50):
            if not context.alive and not graph.alive:break
            time.sleep(.05)
        else:raise AssertionError('Native shutdown flags were not delivered')
        context.close();context.close();context=None
        graph.close();graph.close();graph=None
    print('PASS: native graph reads, shutdown flags and repeated cleanup without Python notification callbacks')
finally:
    if context:context.close()
    if graph:graph.close()
    if jack.poll() is None:jack.terminate();jack.wait(timeout=8)
