# Run with yosys -c. Import the LiveHD cell netlist and give each constant
# load a physical driver before OpenROAD calculates the core area.
foreach lib $::env(LIB_FILES) {
  yosys read_liberty -lib -ignore_miss_dir -ignore_miss_func $lib
}
# Keep empty generated RTL partitions as ordinary modules. Lib cells and
# explicitly declared black boxes keep their original attributes.
yosys select -set lhd_library_cells =A:blackbox
yosys read_verilog -sv -noblackbox $::env(LHD_NETLIST)
yosys hierarchy -check -top $::env(DESIGN_NAME)
yosys flatten -noscopeinfo
# An explicitly declared black box also passes hierarchy -check. Only library
# cells have physical views in this handoff.
yosys select -assert-none =A:blackbox @lhd_library_cells %d
yosys select -assert-none p:* {t:$*}
yosys check -assert
yosys hilomap -hicell {*}$::env(TIEHI_CELL_AND_PORT) -locell {*}$::env(TIELO_CELL_AND_PORT)
yosys write_verilog -noexpr -noattr $::env(RESULTS_DIR)/1_2_yosys.v
