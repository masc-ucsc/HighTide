# Include after the ORFS flow/Makefile. DESIGN_CONFIG is the normal ORFS
# design config. LHD_NETLIST is the cell-mapped Verilog from lhd synth.
LHD_ROUTE_MK := $(abspath $(lastword $(MAKEFILE_LIST)))
LHD_HANDOFF_TCL := $(dir $(LHD_ROUTE_MK))lhd_handoff.tcl
LHD ?= lhd
LHD_MAPPER ?= native
LHD_MAP_DIR := $(abspath $(OBJECTS_DIR)/livehd)
LHD_NETLIST ?= $(LHD_MAP_DIR)/netlist.v
export LHD_NETLIST
# ORFS includes ADDITIONAL_LIBS in LIB_FILES. Macro libraries keep their
# original timing units and interfaces when passed separately to LiveHD.
LHD_CELL_LIBS := $(filter-out $(ADDITIONAL_LIBS),$(LIB_FILES))
lhd_empty :=
lhd_space := $(lhd_empty) $(lhd_empty)
lhd_comma := ,
LHD_MACRO_LIBS := $(subst $(lhd_space),$(lhd_comma),$(strip $(ADDITIONAL_LIBS)))

.PHONY: lhd-route
lhd-route: do-binary-libs
	@test -s "$(LHD_NETLIST)" || { echo "Set LHD_NETLIST to the mapped Verilog" >&2; exit 1; }
	mkdir -p "$(RESULTS_DIR)"
	"$(YOSYS_EXE)" -c "$(LHD_HANDOFF_TCL)"
	cp "$(SDC_FILE)" "$(RESULTS_DIR)/1_2_yosys.sdc"
	$(MAKE) -j1 --no-print-directory -f "$(FLOW_HOME)/Makefile" do-1_synth do-floorplan do-place do-cts do-route do-6_1_fill do-6_1_fill.sdc do-6_report

# Run the synthesis and route stages in order even when parent make uses -j.
.PHONY: lhd-map-route
lhd-map-route:
	mkdir -p "$(LHD_MAP_DIR)"
	"$(PYTHON_EXE)" "$(dir $(LHD_ROUTE_MK))merge_liberty.py" $(foreach p,$(DONT_USE_CELLS),--dont-use '$(p)') "$(LHD_MAP_DIR)/cells.lib" $(LHD_CELL_LIBS)
	"$(LHD)" synth $(VERILOG_FILES) --top "$(DESIGN_NAME)" --workdir "$(LHD_MAP_DIR)/work" --set lhd.jobs=$(NUM_CORES) --set synth.mapper=usyn --set pass.usyn.tmap=$(LHD_MAPPER) --set synth.liberty="$(LHD_MAP_DIR)/cells.lib" $(if $(LHD_MACRO_LIBS),--set synth.macro_liberty="$(LHD_MACRO_LIBS)") $(if $(SYNTH_MEMORY_MAX_BITS),--set synth.memory.max_bits=$(SYNTH_MEMORY_MAX_BITS)) --set synth.sdc="$(SDC_FILE)" --set synth.drop_init=true --emit verilog:"$(LHD_NETLIST)" --result-json "$(LHD_MAP_DIR)/synth.json" -- -D SYNTHESIS $(foreach dir,$(VERILOG_INCLUDE_DIRS),-I"$(dir)") --ignore-assertions --compat=vcs --timescale=1ns/1ps
	$(MAKE) --no-print-directory -f "$(FLOW_HOME)/Makefile" -f "$(LHD_ROUTE_MK)" lhd-route
