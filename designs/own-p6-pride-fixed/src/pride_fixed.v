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
    input [63:0] data_in,
    input [127:0] key_in,
    input clk,
    input rst,
    output [63:0] data_out
    );

reg [63 : 0] data_state;
reg [127 : 0] key_data;

reg [2 : 0] state;
reg [4 : 0] i;

wire [63 : 0] data0, data1, data2, data3, data4, data5,data6, data7, data8;

wire [63 : 0] key_player_i, k1;
wire [127 : 0] key_concat;

wire [7:0] key_0,key_2,key_4,key_6;



wire [7:0] temp0, temp1;
wire [7:0] mult0,mult1,mult2,mult3;

wire [7:0] l1_temp0,l1_temp1,l1_temp2,l1_temp3,l1_temp4;
wire [7:0] l2_temp0,l2_temp1,l2_temp2,l2_temp3,l2_temp4;
wire [7:0] l3_temp0,l3_temp1,l3_temp2,l3_temp3;



// Store S-BOX array
reg [3:0] ROM [0:15];
initial
	begin
		ROM[0] <= 4'h0;
		ROM[1] <= 4'h4;
		ROM[2] <= 4'h8;
		ROM[3] <= 4'hf;
		ROM[4] <= 4'h1;
		ROM[5] <= 4'h5;
		ROM[6] <= 4'he;
		ROM[7] <= 4'h9;
		ROM[8] <= 4'h2;
		ROM[9] <= 4'h7;
		ROM[10] <= 4'ha;
		ROM[11] <= 4'hc;
		ROM[12] <= 4'hb;
		ROM[13] <= 4'hd;
		ROM[14] <= 4'h6;
		ROM[15] <= 4'h3;
	end
	

// pre-whitening Key
assign data0 = {data_state[63], data_state[47], data_state[31], data_state[15], data_state[62], data_state[46], data_state[30], data_state[14], data_state[61], data_state[45], data_state[29], data_state[13], data_state[60], data_state[44], data_state[28], data_state[12], data_state[59], data_state[43], data_state[27], data_state[11], data_state[58], data_state[42], data_state[26], data_state[10], data_state[57], data_state[41], data_state[25], data_state[9], data_state[56], data_state[40], data_state[24], data_state[8], data_state[55], data_state[39], data_state[23], data_state[7], data_state[54], data_state[38], data_state[22], data_state[6], data_state[53], data_state[37], data_state[21], data_state[5], data_state[52], data_state[36], data_state[20], data_state[4], data_state[51], data_state[35], data_state[19], data_state[3], data_state[50], data_state[34], data_state[18], data_state[2], data_state[49], data_state[33], data_state[17], data_state[1], data_state[48], data_state[32], data_state[16], data_state[0]};
// Corrected copy (PRD-06, Dec 17): the whitening key k0 goes through the same bit permutation
// as the round keys (key_player_i); the original XORed key_data[63:0] unpermuted.
wire [63 : 0] k0, k0_player;
assign k0 = key_data[63:0];
assign k0_player = {k0[63], k0[47], k0[31], k0[15], k0[62], k0[46], k0[30], k0[14], k0[61], k0[45], k0[29], k0[13], k0[60], k0[44], k0[28], k0[12], k0[59], k0[43], k0[27], k0[11], k0[58], k0[42], k0[26], k0[10], k0[57], k0[41], k0[25], k0[9], k0[56], k0[40], k0[24], k0[8], k0[55], k0[39], k0[23], k0[7], k0[54], k0[38], k0[22], k0[6], k0[53], k0[37], k0[21], k0[5], k0[52], k0[36], k0[20], k0[4], k0[51], k0[35], k0[19], k0[3], k0[50], k0[34], k0[18], k0[2], k0[49], k0[33], k0[17], k0[1], k0[48], k0[32], k0[16], k0[0]};
assign data1 = data0 ^ k0_player;

// Identical Rounds R         (for R'- take the o/p directly from s-box output)

// Key xor
assign k1 = key_data[127:64];
assign key_player_i = {k1[63], k1[47], k1[31], k1[15], k1[62], k1[46], k1[30], k1[14], k1[61], k1[45], k1[29], k1[13], k1[60], k1[44], k1[28], k1[12], k1[59], k1[43], k1[27], k1[11], k1[58], k1[42], k1[26], k1[10], k1[57], k1[41], k1[25], k1[9], k1[56], k1[40], k1[24], k1[8], k1[55], k1[39], k1[23], k1[7], k1[54], k1[38], k1[22], k1[6], k1[53], k1[37], k1[21], k1[5], k1[52], k1[36], k1[20], k1[4], k1[51], k1[35], k1[19], k1[3], k1[50], k1[34], k1[18], k1[2], k1[49], k1[33], k1[17], k1[1], k1[48], k1[32], k1[16], k1[0]};
assign data2 = data_state ^ key_player_i;

//S-Box
assign data3[3:0] = ROM[data2[3:0]];
assign data3[7:4] = ROM[data2[7:4]];
assign data3[11:8] = ROM[data2[11:8]];
assign data3[15:12] = ROM[data2[15:12]];
assign data3[19:16] = ROM[data2[19:16]];
assign data3[23:20] = ROM[data2[23:20]];
assign data3[27:24] = ROM[data2[27:24]];
assign data3[31:28] = ROM[data2[31:28]];
assign data3[35:32] = ROM[data2[35:32]];
assign data3[39:36] = ROM[data2[39:36]];
assign data3[43:40] = ROM[data2[43:40]];
assign data3[47:44] = ROM[data2[47:44]];
assign data3[51:48] = ROM[data2[51:48]];
assign data3[55:52] = ROM[data2[55:52]];
assign data3[59:56] = ROM[data2[59:56]];
assign data3[63:60] = ROM[data2[63:60]];

// player
assign data4 = {data3[63], data3[59], data3[55], data3[51], data3[47], data3[43], data3[39], data3[35], data3[31], data3[27], data3[23], data3[19], data3[15], data3[11], data3[7], data3[3], data3[62], data3[58], data3[54], data3[50], data3[46], data3[42], data3[38], data3[34], data3[30], data3[26], data3[22], data3[18], data3[14], data3[10], data3[6], data3[2], data3[61], data3[57], data3[53], data3[49], data3[45], data3[41], data3[37], data3[33], data3[29], data3[25], data3[21], data3[17], data3[13], data3[9], data3[5], data3[1], data3[60], data3[56], data3[52], data3[48], data3[44], data3[40], data3[36], data3[32], data3[28], data3[24], data3[20], data3[16], data3[12], data3[8], data3[4], data3[0]};

// multiplication
// for L0
assign temp0 = data4[63:56];
assign temp1 = data4[55:48];
assign mult0 = {temp0[3:0],temp0[7:4]};
assign mult1 = {temp1[3:0],temp1[7:4]};

assign mult2 = mult0 ^ mult1;
assign mult3 = mult2 ^ temp0;

assign data5[55:48] = mult3;
assign data5[63:56] = temp1 ^ mult2;

// for L1
assign l1_temp0 = {data4[35:32],data4[39:36]};
assign l1_temp1 = {data4[46:40],data4[47]};
assign l1_temp2 = {l1_temp0[0],l1_temp0[7:1]};

assign l1_temp3 = l1_temp2 ^ data4[47:40];
assign l1_temp4 = l1_temp3;

assign data5[47:40] = l1_temp3 ^ l1_temp1;
assign data5[39:32] = l1_temp4 ^ l1_temp0;

// for L2
assign l2_temp0 = {data4[27:24],data4[31:28]};
assign l2_temp1 = {l2_temp0[6:0],l2_temp0[7]};
assign l2_temp2 = {data4[16],data4[23:17]};

assign l2_temp3 = l2_temp0 ^ l2_temp2;
assign l2_temp4 = l2_temp3;

assign data5[31:24] = l2_temp3 ^ l2_temp1;
assign data5[23:16] = data4[23:16] ^ l2_temp4;

// for L3
assign l3_temp0 = {data4[11:8],data4[15:12]};
assign l3_temp1 = {data4[3:0],data4[7:4]};

assign l3_temp2 = l3_temp0 ^ l3_temp1;
assign l3_temp3 = l3_temp2 ^ data4[7:0];

assign data5[7:0] = l3_temp3;
assign data5[15:8] =  data4[15:8] ^ l3_temp2;



//ip layer
assign data6 = {data5[63], data5[47], data5[31], data5[15], data5[62], data5[46], data5[30], data5[14], data5[61], data5[45], data5[29], data5[13],data5[60],data5[44],data5[28],data5[12],data5[59],data5[43],data5[27],data5[11],data5[58],data5[42],data5[26],data5[10],data5[57],data5[41],data5[25],data5[9], data5[56], data5[40], data5[24], data5[8],data5[55],data5[39],data5[23],data5[7], data5[54], data5[38],data5[22], data5[6],data5[53], data5[37],data5[21], data5[5], data5[52], data5[36],data5[20], data5[4],data5[51], data5[35], data5[19], data5[3],data5[50], data5[34],data5[18], data5[2], data5[49], data5[33], data5[17], data5[1], data5[48],data5[32], data5[16],data5[0]};

// Post-whitening
assign data7 = data3 ^ k0_player;   // corrected copy: was key_data[63:0]
assign data8 = {data7[63], data7[59], data7[55], data7[51], data7[47], data7[43], data7[39], data7[35], data7[31], data7[27], data7[23], data7[19], data7[15], data7[11], data7[7], data7[3], data7[62], data7[58], data7[54], data7[50], data7[46], data7[42], data7[38], data7[34], data7[30], data7[26], data7[22], data7[18], data7[14], data7[10], data7[6], data7[2], data7[61], data7[57], data7[53], data7[49], data7[45], data7[41], data7[37], data7[33], data7[29], data7[25], data7[21], data7[17], data7[13], data7[9], data7[5], data7[1], data7[60], data7[56], data7[52], data7[48], data7[44], data7[40], data7[36], data7[32], data7[28], data7[24], data7[20], data7[16], data7[12], data7[8], data7[4], data7[0]};

//193 = C1;
//165= A5;
//81= 51;
//197 = C5;

// Key scheduling
assign key_0 = key_data[71:64] + 8'd197;
assign key_2 = key_data[87:80] + 8'd81;
assign key_4 = key_data[103:96] + 8'd165;
assign key_6 = key_data[119:112] + 8'd193;

// Concat key
assign key_concat = {key_data[127:120],key_6[7:0],key_data[111:104],key_4[7:0],key_data[95:88],key_2[7:0],key_data[79:72],key_0[7:0],key_data[63:0]};

// FSM Starts	---->
always @(posedge clk)
		begin
			if(rst == 1'b1)
				begin
					data_state <= 0;
					key_data <= 0;
					i <= 5'b00001;
					state <= 3'b000;
				end
			else
				begin
					case(state)
						3'b000 : 	begin
											data_state <= data_in;
											key_data <= key_in;
											state <= 3'b001;
										end
						3'b001 :		begin				// pre-whitening stage
											data_state <= data1;
											key_data <= key_concat;
											state <= 3'b010;
										end
						
						3'b010 :		begin				// Identical round R
											data_state <= data6;
											key_data <= key_concat;
											i <= i + 5'b00001;
											if (i < 5'd19)
												state <= 3'b010;
											else
												state <= 3'b011;
										end
						
						3'b011 : 	begin				// Post-whitening + R'
											data_state <= data8;
											key_data <= key_concat;
											state <= 3'b100;
										end
						3'b100 :		;
						default : 	;
					endcase
				end
		end

///////////////////////////////////////////////    assign Output      //////////////////////////////////////

assign data_out = data_state;

///////////////////////////////////////////////////////////////////////////////////////////////////////////
endmodule
