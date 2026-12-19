"""Check all Eyeriss platform banks against LEF/LIB and synchronous SRAM models.

Run with python3 designs/src/eyeriss/dev/check_wrappers.py --yosys /path/to/yosys
The behavioral models hold read outputs when disabled/on 1rw writes. They deliberately
exclude same-address simultaneous read/write: Liberty does not specify its value.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import tempfile

from generate_rtl import wrappers

BASE = Path(__file__).resolve().parents[1]
DESIGNS = BASE.parents[1]
MODULES = ["IP_Iact_Addr_SRAM_BRAM", "IP_Iact_Data_SRAM_BRAM",
           "IP_Psum_Data_SRAM_BRAM", "IP_Iact_DATA_Spad_BRAM",
           "IP_Weight_DATA_Spad_BRAM", "IP_Psum_DATA_Spad_BRAM", "IP_Psum_Rearrange_BRAM"]


def run(argv):
    result = subprocess.run(list(map(str, argv)), text=True, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError(f"{argv}:\n{result.stdout}\n{result.stderr}")
    return result.stdout + result.stderr


def model(m):
    name, w, d = m["name"], m["width"], m["depth"] // m["banks"]
    a = d.bit_length()-1
    if m["ports"]["rw"]:
        return f"""module {name}(input rw0_clk, rw0_ce_in, rw0_we_in,
input [{a-1}:0] rw0_addr_in, input [{w-1}:0] rw0_wd_in, output reg [{w-1}:0] rw0_rd_out);
reg [{w-1}:0] mem[0:{d-1}];
always @(posedge rw0_clk) if (rw0_ce_in) begin
 if (rw0_we_in) mem[rw0_addr_in] <= rw0_wd_in;
 else rw0_rd_out <= mem[rw0_addr_in];
end
endmodule
"""
    return f"""module {name}(input w0_clk, w0_ce_in, w0_we_in,
input [{a-1}:0] w0_addr_in, input [{w-1}:0] w0_wd_in, input r0_clk, r0_ce_in,
input [{a-1}:0] r0_addr_in, output reg [{w-1}:0] r0_rd_out);
reg [{w-1}:0] mem[0:{d-1}];
always @(posedge w0_clk) if (w0_ce_in && w0_we_in) mem[w0_addr_in] <= w0_wd_in;
always @(posedge r0_clk) if (r0_ce_in) r0_rd_out <= mem[r0_addr_in];
endmodule
"""


def testbench(m, module):
    w, d, rw = m["width"], m["depth"], m["ports"]["rw"]
    a = d.bit_length() - 1
    b = m["banks"].bit_length() - 1
    # Interleave banks so the live address differs from the returning bank.
    addr = f"{{cycle[{b-1}:0], cycle[{a-1}:{b}]}}" if b else f"cycle[{a-1}:0]"
    # Keep the two port addresses distinct, including during initialization.
    wa = "addr" if rw else "(we ? addr : ~addr)"
    pins = f".clka(clk), .wea(we), .addra({wa}), .dina(wd), "
    pins += ".rsta(1'b0), .douta(q)" if rw else ".clkb(clk), .rstb(1'b0), .addrb(we ? ~addr : addr), .doutb(q)"
    return f"""module tb(input clk);
reg [{a+1}:0] cycle = 0;
wire [{a-1}:0] addr = {addr};
wire we = ~cycle[{a}];
wire [{w-1}:0] wd = cycle[{a-1}:0] ^ (cycle[{a-1}:0] >> {w}) ^ {w}'h53;
wire [{w-1}:0] q;
{module} dut({pins});
reg [{w-1}:0] expected;
reg valid = 0;
always @(posedge clk) begin
    cycle <= cycle + 1;
    if (valid) assert(q === expected);
    if (!we) expected <= wd;
    valid <= !we{" || valid" if rw else ""};
end
endmodule
"""


def check_interfaces(m, lib, lef):
    text = lib.read_text()
    expected = (m["depth"] // m["banks"]).bit_length()-1
    for port in (["rw0"] if m["ports"]["rw"] else ["w0", "r0"]):
        bus = re.search(r"bus\s*\(\s*" + port + r"_addr_in\s*\)\s*\{\s*bus_type\s*:\s*(\w+)", text)
        assert bus, (lib, port)
        typ = re.search(r"type\s*\(\s*" + bus[1] + r"\s*\)\s*\{([^}]+)", text)
        width = int(re.search(r"bit_width\s*:\s*(\d+)", typ[1])[1])
        assert width == expected, (lib, port, width, expected)
        pins = re.findall(r"^\s*PIN\s+" + port + r"_addr_in\[(\d+)\]", lef.read_text(), re.M)
        assert sorted(map(int, pins)) == list(range(expected)), (lef, port, pins)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yosys", required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="eyeriss-banks-") as temp:
        work = Path(temp)
        for platform in ("asap7", "nangate45", "sky130hd"):
            cfg = json.loads((BASE / f"dev/generated/fakeram_{platform}.cfg").read_text())
            rendered = work / "wrappers.v"
            rendered.write_text(wrappers((BASE / "dev/macros_template.v").read_text(), cfg))
            for m, module in zip(cfg["srams"], MODULES, strict=True):
                lib = DESIGNS / platform / "eyeriss/sram/lib" / (m["name"] + ".lib")
                lef = DESIGNS / platform / "eyeriss/sram/lef" / (m["name"] + ".lef")
                check_interfaces(m, lib, lef)
                (work / "model.v").write_text(model(m))
                (work / "tb.v").write_text(testbench(m, module))
                run([args.yosys, "-q", "-p",
                     f"read_verilog -formal -sv {rendered} {work / 'model.v'} {work / 'tb.v'}; "
                     "prep -top tb; async2sync; chformal -lower; "
                     f"sim -clock clk -n {3*m['depth']+2 if m['ports']['rw'] else 2*m['depth']+2} -assert tb"])
                print(platform, module, m["banks"], "banks", flush=True)
                script = work / "check.ys"
                script.write_text(f'read_liberty -lib {lib}\nread_verilog {rendered}\nhierarchy -check -top {module}\nproc\nflatten\nopt_clean\nwrite_json {work / "net.json"}\n')
                log = run([args.yosys, "-Q", "-T", "-s", script])
                assert "Resizing cell port" not in log, log
                top = json.loads((work / "net.json").read_text())["modules"][module]
                counts = Counter(c["type"] for c in top["cells"].values())
                assert counts[m["name"]] == m["banks"], counts
                assert not top.get("memories"), top.get("memories")
    print("PASS: 21 wrapper/platform combinations; LEF/LIB widths, bank counts and full address-space simulation")


if __name__ == "__main__":
    main()
