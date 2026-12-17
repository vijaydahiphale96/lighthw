`timescale 1ns / 1ps
//////////////////////////////////////////////////////////////////////////////////
// Company: 
// Engineer: 
// 
// Create Date:    17:30:44 11/02/2017 
// Design Name: 
// Module Name:    ANU_V3_TOP 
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
module ANU_V3_TOP(
    input [31:0] msb_in,
    input [31:0] lsb_in,
    input [127:0] key_in,
    input clk,
    input rst,
    output [63:0] data_out
    );

reg [31 : 0] msb_data, lsb_data;
reg [127 : 0] key_data;

reg [2 : 0] state;
reg [4 : 0] i;

wire [31 : 0] data0, data1, data2;
wire [3 : 0] data3, data4;
wire [4 : 0]data5;

wire [31 : 0] msb_player, lsb_player;
wire [127 : 0] key_concat, key_shift;

// Store S-BOX array
reg [3:0] ROM [0:15];
initial
	begin
		ROM[0] <= 4'h2;
		ROM[1] <= 4'h9;
		ROM[2] <= 4'h7;
		ROM[3] <= 4'hE;
		ROM[4] <= 4'h1;
		ROM[5] <= 4'hC;
		ROM[6] <= 4'hA;
		ROM[7] <= 4'h0;
		ROM[8] <= 4'h4;
		ROM[9] <= 4'h3;
		ROM[10] <= 4'h8;
		ROM[11] <= 4'hD;
		ROM[12] <= 4'hF;
		ROM[13] <= 4'h6;
		ROM[14] <= 4'h5;
		ROM[15] <= 4'hB;
	end

// Data S-Box
assign data0[3 : 0] = ROM [{msb_data[0], msb_data[31 : 29]}];
assign data0[7 : 4] = ROM [msb_data[4 : 1]];
assign data0[11 : 8] = ROM [msb_data[8 : 5]];
assign data0[15 : 12] = ROM [msb_data[12 : 9]];
assign data0[19 : 16] = ROM [msb_data[16 : 13]];
assign data0[23 : 20] = ROM [msb_data[20 : 17]];
assign data0[27 : 24] = ROM [msb_data[24 : 21]];
assign data0[31 : 28] = ROM [msb_data[28 : 25]];

assign data1[3 : 0] = ROM [msb_data[11 : 8]];
assign data1[7 : 4] = ROM [msb_data[15 : 12]];
assign data1[11 : 8] = ROM [msb_data[19 : 16]];
assign data1[15 : 12] = ROM [msb_data[23 : 20]];
assign data1[19 : 16] = ROM [msb_data[27 : 24]];
assign data1[23 : 20] = ROM [msb_data[31 : 28]];
assign data1[27 : 24] = ROM [msb_data[3 : 0]];
assign data1[31 : 28] = ROM [msb_data[7 : 4]];

// Data XOR
assign data2 = data0 ^ data1 ^ lsb_data[31 : 0] ^ key_data[31 : 0];

// Data P-Layer
assign lsb_player = {msb_data[15],msb_data[10],msb_data[7],msb_data[2],msb_data[14],msb_data[11],msb_data[6],msb_data[3],msb_data[13],msb_data[8],msb_data[5],msb_data[0],msb_data[12],msb_data[9],msb_data[4],msb_data[1],msb_data[17],msb_data[20],msb_data[25],msb_data[28],msb_data[16],msb_data[21],msb_data[24],msb_data[29],msb_data[19],msb_data[22],msb_data[27],msb_data[30],msb_data[18],msb_data[23],msb_data[26],msb_data[31]};
assign msb_player = {data2[15],data2[10],data2[7],data2[2],data2[14],data2[11],data2[6],data2[3],data2[13],data2[8],data2[5],data2[0],data2[12],data2[9],data2[4],data2[1],data2[17],data2[20],data2[25],data2[28],data2[16],data2[21],data2[24],data2[29],data2[19],data2[22],data2[27],data2[30],data2[18],data2[23],data2[26],data2[31]};
											
// Key Schedulling starts  --->>
// <<<<13
assign key_shift = {key_data[114 : 0], key_data[127 : 115]};

// Key S-box
assign data3 = ROM [key_shift[3 : 0]];
assign data4 = ROM [key_shift[7 : 4]];

// RC XOR
assign data5 = key_shift[63 : 59] ^ i;

// Concat key
assign key_concat = {key_shift[127 : 64], data5[4 : 0], key_shift[58 : 8], data4[3 : 0], data3[3 : 0]};

// FSM Starts	---->
always @(posedge clk)
		begin
			if(rst == 1'b1)
				begin
					msb_data <= 0;
					lsb_data <= 0;
					key_data <= 0;
					i <= 5'b00000;
					state <= 3'b000;
				end
			else
				begin
					case(state)
						3'b000 : 	begin
											msb_data <= msb_in;
											lsb_data <= lsb_in;
											key_data <= key_in;
											state <= 3'b001;
										end
						3'b001 : 	begin
											msb_data <= msb_player;
											lsb_data <= lsb_player;
											key_data <= key_concat;
											i <= i + 5'b00001;
											if (i < 5'b11000)
												state <= 3'b001;
											else
												state <= 3'b010;
										end
						3'b010 :		;
						default : 	;
					endcase
				end
		end

///////////////////////////////////////////////    assign Output      //////////////////////////////////////

assign data_out = {msb_data, lsb_data};

///////////////////////////////////////////////////////////////////////////////////////////////////////////
endmodule
