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
reg [3 : 0] i2;

wire [15 : 0] data0, data1, data2;
wire [3 : 0] data3, data4;
wire [4 : 0]data5;

wire [31 : 0] msb_player, lsb_player;
wire [127 : 0] key_concat;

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

assign data1[3 : 0] = ROM [msb_data[11 : 8]];
assign data1[7 : 4] = ROM [msb_data[15 : 12]];
assign data1[11 : 8] = ROM [msb_data[19 : 16]];
assign data1[15 : 12] = ROM [msb_data[23 : 20]];

// Data XOR
assign data2 = data0 ^ data1 ^ lsb_data[15 : 0] ^ key_data[15 : 0];

// Data P-Layer
assign lsb_player = {msb_data[15],msb_data[10],msb_data[7],msb_data[2],msb_data[14],msb_data[11],msb_data[6],msb_data[3],msb_data[13],msb_data[8],msb_data[5],msb_data[0],msb_data[12],msb_data[9],msb_data[4],msb_data[1],msb_data[17],msb_data[20],msb_data[25],msb_data[28],msb_data[16],msb_data[21],msb_data[24],msb_data[29],msb_data[19],msb_data[22],msb_data[27],msb_data[30],msb_data[18],msb_data[23],msb_data[26],msb_data[31]};
assign msb_player = {lsb_data[15],lsb_data[10],lsb_data[7],lsb_data[2],lsb_data[14],lsb_data[11],lsb_data[6],lsb_data[3],lsb_data[13],lsb_data[8],lsb_data[5],lsb_data[0],lsb_data[12],lsb_data[9],lsb_data[4],lsb_data[1],lsb_data[17],lsb_data[20],lsb_data[25],lsb_data[28],lsb_data[16],lsb_data[21],lsb_data[24],lsb_data[29],lsb_data[19],lsb_data[22],lsb_data[27],lsb_data[30],lsb_data[18],lsb_data[23],lsb_data[26],lsb_data[31]};
											
// Key Schedulling starts  --->>
// Key S-box
assign data3 = ROM [key_data[3 : 0]];
assign data4 = ROM [key_data[7 : 4]];

// RC XOR
assign data5 = key_data[63 : 59] ^ i;

// Concat key
assign key_concat = {key_data[127 : 64], data5[4 : 0], key_data[58 : 8], data4[3 : 0], data3[3 : 0]};

// FSM Starts	---->
always @(posedge clk)
		begin
			if(rst == 1'b1)
				begin
					msb_data <= 0;
					lsb_data <= 0;
					key_data <= 0;
					i <= 5'b00000;
					i2 <= 4'b0000;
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
											msb_data <= {msb_data[15 : 0], msb_data[31 : 16]};
											lsb_data <= {data2[15 : 0], lsb_data[31 : 16]};
											i2 <= i2 + 4'b0001;
											if (i2< 4'b0001)
												begin
												key_data <= {key_data[15 : 0], key_data[127 : 16]};   
												state <= 3'b001;
												end
											else
												begin
												key_data <= {key_data[98 : 0], key_data[127 : 99]}; 	
												i2 <= 4'b0000;
												state <= 3'b010;
												end
										end
						3'b010 : 	begin
											msb_data <= msb_player;
											lsb_data <= lsb_player;
											key_data <= key_concat;
											i <= i + 5'b00001;
											if (i < 5'b11000)
												state <= 3'b001;
											else
												state <= 3'b011;
										end
						3'b011 : 	;
						default : 	;
					endcase
				end
		end

///////////////////////////////////////////////    assign Output      //////////////////////////////////////

assign data_out = {msb_data, lsb_data};

///////////////////////////////////////////////////////////////////////////////////////////////////////////
endmodule
