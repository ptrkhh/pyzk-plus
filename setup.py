# -*- coding: utf-8 -*-
from setuptools import setup

with open('README.md', encoding='utf-8') as f:
    long_description = f.read()

setup(
    name='pyzk-plus',
    version='0.10.0',
    description='an unofficial library of zksoftware fingerprint device',
    long_description=long_description,
    long_description_content_type='text/markdown',
    url='https://github.com/ptrkhh/pyzk-plus',
    author='Fanani M. Ihsan',
    author_email='fanani.mi@gmail.com',
    maintainer='ptrkhh',
    license='GPL-2.0-only',
    packages=['zk'],
    keywords=[
        'zk',
        'pyzk',
        'pyzk-plus',
        'zksoftware',
        'attendance machine',
        'fingerprint',
        'biometrics',
        'security'
    ],
    zip_safe=False
)