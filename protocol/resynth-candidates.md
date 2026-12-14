# Re-synthesis candidates (PRD-02 FR-13)

Part of the protocol frozen with tag `protocol-v1`. PRD-06 makes the final pick; this file gives
the selection rule and a seed list. Every repository below comes from GitHub's search API on the
date shown in `resynth-seed.json`. None was typed from memory, and none has been checked beyond
its API metadata.

## Selection rule

A design is a candidate when all of these hold:
1. **Open licence.** GitHub has to recognize an open licence. A permissive licence can be
   redistributed. A copyleft licence can be redistributed under its own terms, and PRD-10 credits
   it. A repository with no licence, or one GitHub can't identify, is `unclear`: Vijay is asked
   (AGENTS section 4), and the design is linked, never released.
2. **Readable HDL.** Verilog, or VHDL that Yosys reads through the GHDL plugin (PRD-01 FR-2).
3. **In-scope primitive.** A primitive from `ciphers.yaml`, or any Ascon variant.
4. **A published result.** Preferably a published area or speed number to compare with: a paper in
   the included set, or one the repository cites. This is needed for RQ4's rank comparison.
5. **Coverage.** At least 2 Ascon designs, and about 10 designs in all.
6. **Vijay's own designs.** P3 (RECTANGLE datapaths), P5 (ANU datapaths) and P6 (PRIDE and PRESENT)
   are in, from `designs/own-p3/src/`, `own-p5/src/` and `own-p6/src/`. Vijay copies them in
   before PRD-06; as of Dec 13 they are not on the laptop.

PRD-06 also adds the code links found in PRD-04 (`extract/code-links.csv`).

## Seed list (GitHub search, best match first; top 5 per cipher and language)

The search terms are the cipher's name, plus "cipher" for block ciphers. Many hits are false
matches (another project whose description mentions the name); PRD-06 checks each one before use.

| Primitive | Repository | Language | Licence | Class | Stars | Last push |
|---|---|---|---|---|---|---|
| Ascon | [IHP-GmbH/TO_Apr2025](https://github.com/IHP-GmbH/TO_Apr2025) | Verilog | Apache-2.0 | permissive | 23 | 2026-04-27 |
| Ascon | [secworks/ascon](https://github.com/secworks/ascon) | Verilog | MIT | permissive | 11 | 2024-11-27 |
| Ascon | [aneeshkandi14/ascon-hw-public](https://github.com/aneeshkandi14/ascon-hw-public) | Verilog | none | unclear | 26 | 2024-07-03 |
| Ascon | [GMUCERG/Ascon](https://github.com/GMUCERG/Ascon) | Verilog | GPL-3.0 | copyleft | 7 | 2021-01-30 |
| Ascon | [Qtruongk/ASCON_RESEARCH](https://github.com/Qtruongk/ASCON_RESEARCH) | Verilog | none | unclear | 0 | 2026-06-17 |
| Ascon | [isec-tugraz/ascon_hardware](https://github.com/isec-tugraz/ascon_hardware) | VHDL | Apache-2.0 | permissive | 21 | 2017-08-21 |
| Ascon | [isec-tugraz/memsec](https://github.com/isec-tugraz/memsec) | VHDL | GPL-3.0 | copyleft | 26 | 2018-06-19 |
| Ascon | [hadipourh/CryptoHDL](https://github.com/hadipourh/CryptoHDL) | VHDL | GPL-3.0 | copyleft | 30 | 2021-11-29 |
| Ascon | [ascon/ascon-hardware-sca](https://github.com/ascon/ascon-hardware-sca) | VHDL | GPL-3.0 | copyleft | 22 | 2023-02-22 |
| Ascon | [hgrosz/ascon_dom](https://github.com/hgrosz/ascon_dom) | VHDL | GPL-3.0 | copyleft | 11 | 2017-06-13 |
| PRESENT | [saiedhk/PresentCryptoEngine](https://github.com/saiedhk/PresentCryptoEngine) | Verilog | MIT | permissive | 13 | 2016-02-27 |
| PRESENT | [freecores/present_encryptor](https://github.com/freecores/present_encryptor) | Verilog | none | unclear | 2 | 2014-07-17 |
| PRESENT | [BalaDhinesh/Accelerating_Standard_and_Modified_AES128](https://github.com/BalaDhinesh/Accelerating_Standard_and_Modified_AES128) | Verilog | none | unclear | 36 | 2021-12-10 |
| PRESENT | [jinyier/CAD4EM](https://github.com/jinyier/CAD4EM) | Verilog | Apache-2.0 | permissive | 3 | 2021-06-09 |
| PRESENT | [lnis-uofu/FPGA_Secured_Bitstream](https://github.com/lnis-uofu/FPGA_Secured_Bitstream) | Verilog | MIT | permissive | 8 | 2026-01-10 |
| PRESENT | [CMemeletzoglou/PRESENT](https://github.com/CMemeletzoglou/PRESENT) | VHDL | MIT | permissive | 5 | 2023-06-27 |
| PRESENT | [ThorbenMoos/Cloneless1](https://github.com/ThorbenMoos/Cloneless1) | VHDL | GPL-3.0 | copyleft | 29 | 2026-07-30 |
| PRESENT | [emse-sas-lab/SCAbox-ip](https://github.com/emse-sas-lab/SCAbox-ip) | VHDL | MIT | permissive | 7 | 2021-03-15 |
| PRESENT | [KULeuven-COSIC/UnrolledBlockCiphers](https://github.com/KULeuven-COSIC/UnrolledBlockCiphers) | VHDL | MIT | permissive | 10 | 2017-04-18 |
| CLEFIA | [jeckside/crypto-circuit-records](https://github.com/jeckside/crypto-circuit-records) | Verilog | NOASSERTION | unclear | 1 | 2026-12-13 |
| LEA | [LadonAl/LEA-FPGA](https://github.com/LadonAl/LEA-FPGA) | Verilog | none | unclear | 0 | 2019-06-24 |
| LEA | [Fraunhofer-AISEC/leakres-updatable-SoC](https://github.com/Fraunhofer-AISEC/leakres-updatable-SoC) | VHDL | GPL-2.0 | copyleft | 5 | 2020-10-26 |
| LEA | [quytui1612/neorv32_bitmanip](https://github.com/quytui1612/neorv32_bitmanip) | VHDL | BSD-3-Clause | permissive | 0 | 2026-10-30 |
| SIMON | [vernamlab/Lightweight-Threshold-Implementations](https://github.com/vernamlab/Lightweight-Threshold-Implementations) | Verilog | MIT | permissive | 7 | 2017-05-11 |
| SIMON | [HEADS-UNCC/SimonCipherVerilog](https://github.com/HEADS-UNCC/SimonCipherVerilog) | Verilog | MIT | permissive | 6 | 2020-05-18 |
| SIMON | [TinyTapeout/tinytapeout-03](https://github.com/TinyTapeout/tinytapeout-03) | Verilog | Apache-2.0 | permissive | 17 | 2024-03-18 |
| SIMON | [Lasya-Hegde/Simon-Digital-Chip](https://github.com/Lasya-Hegde/Simon-Digital-Chip) | Verilog | none | unclear | 5 | 2025-09-19 |
| SIMON | [ieee-ceda-datc/First-Commercial-Benchmarking-SiemensEDA](https://github.com/ieee-ceda-datc/First-Commercial-Benchmarking-SiemensEDA) | Verilog | BSD-3-Clause | permissive | 22 | 2025-10-26 |
| SIMON | [inmcm/Simon_Speck_Ciphers](https://github.com/inmcm/Simon_Speck_Ciphers) | VHDL | MIT | permissive | 104 | 2018-07-21 |
| SIMON | [samvartaka/simon_vhdl](https://github.com/samvartaka/simon_vhdl) | VHDL | GPL-2.0 | copyleft | 10 | 2015-07-24 |
| SIMON | [robertguetzkow/speck-cipher-hardware](https://github.com/robertguetzkow/speck-cipher-hardware) | VHDL | MIT | permissive | 1 | 2019-04-18 |
| SPECK | [OnyxRTL/CipherCore](https://github.com/OnyxRTL/CipherCore) | Verilog | Apache-2.0 | permissive | 53 | 2026-11-14 |
| SPECK | [FlorianFrank/SPECK_Cipher_Verilog](https://github.com/FlorianFrank/SPECK_Cipher_Verilog) | Verilog | none | unclear | 3 | 2026-03-25 |
| SPECK | [AlexGuseinov/lwc-synth-bench](https://github.com/AlexGuseinov/lwc-synth-bench) | Verilog | MIT | permissive | 0 | 2026-10-10 |
| SPECK | [markcusRichardson/Speck64-96](https://github.com/markcusRichardson/Speck64-96) | VHDL | none | unclear | 0 | 2025-05-28 |
| GIFT | [secworks/gift](https://github.com/secworks/gift) | Verilog | BSD-2-Clause | permissive | 9 | 2021-08-31 |
| GIFT | [YashasManjunath7/cipher](https://github.com/YashasManjunath7/cipher) | Verilog | none | unclear | 0 | 2024-09-23 |
| GIFT | [jakzar/GIFT_cipher](https://github.com/jakzar/GIFT_cipher) | Verilog | none | unclear | 1 | 2025-06-19 |
| GIFT | [AlexGuseinov/Dipper-lightweight-cipher](https://github.com/AlexGuseinov/Dipper-lightweight-cipher) | Verilog | none | unclear | 0 | 2026-10-10 |
| GIFT | [apoorvajangir123/GIFT](https://github.com/apoorvajangir123/GIFT) | VHDL | none | unclear | 1 | 2021-05-11 |
| GIFT | [qantik/The-Area-Latency-Symbiosis](https://github.com/qantik/The-Area-Latency-Symbiosis) | VHDL | GPL-3.0 | copyleft | 1 | 2021-01-29 |
| GIFT | [jugal-gandhi/JSC](https://github.com/jugal-gandhi/JSC) | VHDL | none | unclear | 0 | 2026-07-11 |
| GIFT | [elll901/Tubes-Kelompok-17-GIFT-COFB](https://github.com/elll901/Tubes-Kelompok-17-GIFT-COFB) | VHDL | none | unclear | 0 | 2022-12-22 |
| SKINNY | [skhanx86/skinnyCipher](https://github.com/skhanx86/skinnyCipher) | Verilog | none | unclear | 0 | 2024-12-28 |
| SKINNY | [uclcrypto/aead_modes_leveled_hw](https://github.com/uclcrypto/aead_modes_leveled_hw) | Verilog | NOASSERTION | unclear | 2 | 2022-07-09 |
| SKINNY | [mustafa-khairallah/skinny_128_384_plus_sca](https://github.com/mustafa-khairallah/skinny_128_384_plus_sca) | Verilog | MIT | permissive | 0 | 2021-11-03 |
| SKINNY | [AlexGuseinov/beyond-individual-components](https://github.com/AlexGuseinov/beyond-individual-components) | Verilog | MIT | permissive | 0 | 2026-09-13 |
| RECTANGLE | [ybhphoenix/RECTANGLE_HW](https://github.com/ybhphoenix/RECTANGLE_HW) | Verilog | none | unclear | 3 | 2015-11-19 |
| RECTANGLE | [icy-chidam/Rectangle_Cipher](https://github.com/icy-chidam/Rectangle_Cipher) | Verilog | MIT | permissive | 0 | 2025-04-16 |
| RECTANGLE | [Sourish01/Rectangle_Cipher_Encryption](https://github.com/Sourish01/Rectangle_Cipher_Encryption) | Verilog | none | unclear | 0 | 2025-05-12 |
| RECTANGLE | [rahulpbelani/Hybrid_BORON_Lightweight_Cipher](https://github.com/rahulpbelani/Hybrid_BORON_Lightweight_Cipher) | Verilog | none | unclear | 0 | 2025-04-28 |
| PRIDE | [TinyTapeout/ttihp25a-magic-fill](https://github.com/TinyTapeout/ttihp25a-magic-fill) | Verilog | none | unclear | 0 | 2025-03-21 |
| PRINCE | [secworks/prince](https://github.com/secworks/prince) | Verilog | BSD-2-Clause | permissive | 12 | 2026-12-01 |
| PRINCE | [secworks/aes_mask](https://github.com/secworks/aes_mask) | Verilog | BSD-2-Clause | permissive | 7 | 2021-05-13 |
| PRINCE | [Saakshi1504/PRINCE-BlockCipher](https://github.com/Saakshi1504/PRINCE-BlockCipher) | Verilog | none | unclear | 0 | 2025-06-20 |
| PRINCE | [ChairImpSec/TSMp-OTSM](https://github.com/ChairImpSec/TSMp-OTSM) | Verilog | none | unclear | 1 | 2026-01-04 |
| PRINCE | [huljar/prince-vhdl](https://github.com/huljar/prince-vhdl) | VHDL | MIT | permissive | 8 | 2021-03-05 |
| PRINCE | [Chair-for-Security-Engineering/SPEEDY](https://github.com/Chair-for-Security-Engineering/SPEEDY) | VHDL | GPL-3.0 | copyleft | 3 | 2021-07-16 |
| LED | [michaelehab/AES-Verilog](https://github.com/michaelehab/AES-Verilog) | Verilog | none | unclear | 152 | 2022-07-31 |
| LED | [AhmedSobhy01/AES-Verilog](https://github.com/AhmedSobhy01/AES-Verilog) | Verilog | MIT | permissive | 18 | 2025-06-07 |
| LED | [TinyTapeout/tinytapeout-02](https://github.com/TinyTapeout/tinytapeout-02) | Verilog | Apache-2.0 | permissive | 32 | 2024-03-27 |
| LED | [no-more-human/FPGA-AntiPeep-CipherLock](https://github.com/no-more-human/FPGA-AntiPeep-CipherLock) | Verilog | MIT | permissive | 2 | 2026-11-04 |
| LED | [BitOpenFPGA/Arty-A7-FPGA-Projects](https://github.com/BitOpenFPGA/Arty-A7-FPGA-Projects) | - | none | unclear | 11 | 2020-10-07 |
| LED | [aletempiac/DES-cracker](https://github.com/aletempiac/DES-cracker) | VHDL | none | unclear | 19 | 2019-07-07 |
| Midori | [md-raz/inv-ced](https://github.com/md-raz/inv-ced) | Verilog | Apache-2.0 | permissive | 0 | 2026-11-11 |
| Midori | [tomirio619/Midori](https://github.com/tomirio619/Midori) | VHDL | none | unclear | 4 | 2018-07-14 |
| Piccolo | [nickmilkas/Piccolo_Cipher](https://github.com/nickmilkas/Piccolo_Cipher) | VHDL | none | unclear | 1 | 2025-02-25 |
| Piccolo | [aabotaleb/FPGA-Piccolo-Ultra-weight-block-cipher-Encryption-On-ZYNQ-XC7Z020](https://github.com/aabotaleb/FPGA-Piccolo-Ultra-weight-block-cipher-Encryption-On-ZYNQ-XC7Z020) | VHDL | Apache-2.0 | permissive | 2 | 2018-10-10 |
| Piccolo | [ApollonAlex/ApollonAlex-HW](https://github.com/ApollonAlex/ApollonAlex-HW) | VHDL | none | unclear | 0 | 2026-10-17 |
| TWINE | [nttlinh21/RTL-Design-of-TWINE-80-Block-Cipher-in-Verilog](https://github.com/nttlinh21/RTL-Design-of-TWINE-80-Block-Cipher-in-Verilog) | Verilog | none | unclear | 0 | 2025-06-15 |
| KATAN | [asgardee/KATAN16](https://github.com/asgardee/KATAN16) | VHDL | none | unclear | 1 | 2020-04-20 |
| KATAN | [ayoubSoussi/QuarkIP](https://github.com/ayoubSoussi/QuarkIP) | VHDL | none | unclear | 2 | 2020-04-16 |
| KLEIN | [GongZheng/KLEIN](https://github.com/GongZheng/KLEIN) | Verilog | none | unclear | 3 | 2020-10-25 |
| KLEIN | [TinyTapeout/tt02-skullart](https://github.com/TinyTapeout/tt02-skullart) | Verilog | Apache-2.0 | permissive | 0 | 2022-12-07 |
| KLEIN | [huljar/klein-vhdl](https://github.com/huljar/klein-vhdl) | VHDL | MIT | permissive | 2 | 2018-09-07 |
| ANU | [saiedhk/AnubisCryptoEngine](https://github.com/saiedhk/AnubisCryptoEngine) | Verilog | MIT | permissive | 1 | 2016-02-26 |
| LBlock | [aris-gt/LBlock_HW_Accelerator](https://github.com/aris-gt/LBlock_HW_Accelerator) | VHDL | none | unclear | 0 | 2025-10-30 |
| LBlock | [vasilis-andreikos/lblock-cipher-fpga](https://github.com/vasilis-andreikos/lblock-cipher-fpga) | VHDL | none | unclear | 0 | 2026-03-14 |
| mCrypton | [huljar/mcrypton-vhdl](https://github.com/huljar/mcrypton-vhdl) | VHDL | MIT | permissive | 1 | 2018-09-07 |
| CRAFT | [printTanmai/PatchCraft](https://github.com/printTanmai/PatchCraft) | Verilog | NOASSERTION | unclear | 0 | 2026-04-28 |
| CRAFT | [krahul1605/Power-Optimized-FPGA-Implementation-of-ASCON-128](https://github.com/krahul1605/Power-Optimized-FPGA-Implementation-of-ASCON-128) | Verilog | none | unclear | 0 | 2026-07-15 |
| CRAFT | [miniCoder6/RV5](https://github.com/miniCoder6/RV5) | Verilog | none | unclear | 0 | 2026-04-24 |
| CRAFT | [shreyxvsh/rv5](https://github.com/shreyxvsh/rv5) | Verilog | none | unclear | 0 | 2026-04-24 |
| CRAFT | [AHMADALIPARR/NovaDag](https://github.com/AHMADALIPARR/NovaDag) | VHDL | NOASSERTION | unclear | 0 | 2026-11-20 |

Searched 2026-12-14T02:49:05Z. Distinct repositories: 84. Ascon repositories with an open licence: 8.

Searches that failed (reported, not retried silently):

- SKINNY (VHDL): HTTPStatusError: Client error '403 rate limit exceeded' for url 'https://api.github.com/search/repositories?q=%22SKINNY%22+cipher+in%3Aname%2Cdescription%2Creadme+language%3AVHDL&per_page=5'
For more information check
