`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date:    00:32:03 02/09/2018 
// Design Name: 
// Module Name:    present 
// Project Name: 
// Target Devices: 
// Tool versions: 
// Description: 
//
// Dependencies: 
//
// Revision: 
// Revision 0.01 - File Created
// Additional Comments: 
//
//////////////////////////////////////////////////////////////////////////////////
module present(
    input [63:0] data_in,
    input [127:0] key_in,
    input clk,
    input rst,
    output [63:0] data_out
    );

reg [63 : 0] data_state;
reg [127 : 0] key_data;

reg [1 : 0] state;
reg [5 : 0] i;

wire [63 : 0] data1,data2, data7, data6;

wire [63 : 0]  k1,k0,ks;//kx1,kx0;
wire [127:0] key_concat;

wire [4 : 0] x;

// Store S-BOX array
reg [3:0] ROM [0:15];//0xc,5,6,0xb,9,0,0xa,0xd,3,0xe,0xf,8,4,7,1,2
initial
	begin
		ROM[0] <= 4'hc;
		ROM[1] <= 4'h5;
		ROM[2] <= 4'h6;
		ROM[3] <= 4'hb;
		ROM[4] <= 4'h9;
		ROM[5] <= 4'h0;
		ROM[6] <= 4'ha;
		ROM[7] <= 4'hd;
		ROM[8] <= 4'h3;
		ROM[9] <= 4'he;
		ROM[10] <= 4'hf;
		ROM[11] <= 4'h8;
		ROM[12] <= 4'h4;
		ROM[13] <= 4'h7;
		ROM[14] <= 4'h1;
		ROM[15] <= 4'h2;
	end
	

// Identical Rounds R
assign data2 =data_state ^ key_data[127:64];

//S-Box
assign data7[3:0] = ROM[data2[3:0]];
assign data7[7:4] = ROM[data2[7:4]];
assign data7[11:8] = ROM[data2[11:8]];
assign data7[15:12] = ROM[data2[15:12]];
assign data7[19:16] = ROM[data2[19:16]];
assign data7[23:20] = ROM[data2[23:20]];
assign data7[27:24] = ROM[data2[27:24]];
assign data7[31:28] = ROM[data2[31:28]];
assign data7[35:32] = ROM[data2[35:32]];
assign data7[39:36] = ROM[data2[39:36]];
assign data7[43:40] = ROM[data2[43:40]];
assign data7[47:44] = ROM[data2[47:44]];
assign data7[51:48] = ROM[data2[51:48]];
assign data7[55:52] = ROM[data2[55:52]];
assign data7[59:56] = ROM[data2[59:56]];
assign data7[63:60] = ROM[data2[63:60]];

//p layer
assign data6 = {data7[63], data7[59], data7[55], data7[51], data7[47], data7[43], data7[39], data7[35], data7[31], data7[27], data7[23], data7[19], data7[15], data7[11], data7[7], data7[3], data7[62], data7[58], data7[54], data7[50], data7[46], data7[42], data7[38], data7[34], data7[30], data7[26], data7[22], data7[18], data7[14], data7[10], data7[6], data7[2], data7[61], data7[57], data7[53], data7[49], data7[45], data7[41], data7[37], data7[33], data7[29], data7[25], data7[21], data7[17], data7[13], data7[9], data7[5], data7[1], data7[60], data7[56], data7[52], data7[48], data7[44], data7[40], data7[36], data7[32], data7[28], data7[24], data7[20], data7[16], data7[12], data7[8], data7[4], data7[0]};
// Key scheduling

assign k1={key_data[66:64],key_data[63:3]};		//MSB
assign k0={key_data[2:0],key_data[127:67]};		//LSB

//Sbox
assign ks = {ROM[k1[63:60]],ROM[k1[59:56]],k1[55:0]};


// XOR round counter
assign x={ks[2:0],k0[63:62]}^i ;
//assign kx1={ks[63:3],x[4:2]};		//MSB
//assign kx0={x[1:0],k0[61:0]};		//LSB

//concat
assign key_concat={ks[63:3],x,k0[61:0]};

//post whitening
assign data1= data_state^key_data[127:64];

// FSM Starts	---->
always @(posedge clk)
		begin
			if(rst == 1'b1)
				begin
					data_state <= 0;
					key_data <= 0;
					i <= 6'b000001;
					state <= 2'b00;
				end
			else
				begin
					case(state)
						2'b00 : 	begin
											data_state <= data_in;
											key_data <= key_in;
											state <= 2'b01;
										end
						2'b01 :		begin				//Rounds
											data_state <= data6;
											key_data <= key_concat;
											i <= i + 6'b000001;
											if (i < 6'b011111)
												state <= 2'b01;
												
											else
											state <= 2'b10;
										end
						
						2'b10 : begin
										data_state <= data1 ; 
										state<=2'b11;
									end
									
						2'b11 : ;
						
						
						default : 	;
					endcase
				end
		end

///////////////////////////////////////////////    assign Output      //////////////////////////////////////

assign data_out = data_state;

///////////////////////////////////////////////////////////////////////////////////////////////////////////
endmodule

