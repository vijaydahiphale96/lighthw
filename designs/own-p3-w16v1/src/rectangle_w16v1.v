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
    input [15:0] data_in_0,
    input [15:0] data_in_1,
	 input [15:0] data_in_2,
	 input [15:0] data_in_3,
	 input [31:0] key_in_0,
	 input [31:0] key_in_1,
	 input [31:0] key_in_2,
	 input [31:0] key_in_3,
    input clk,
    input rst,
    output [63:0] data_out
    );

reg [15 : 0] data_row_0, data_row_1,data_row_2, data_row_3;
reg [31 : 0] key_row_0, key_row_1, key_row_2, key_row_3;

reg [2 : 0] state;
reg [4 : 0] i;
reg [1 : 0] i2;

wire [3 : 0] data0, data1, data2, data3;    //  for data XOR with key
wire [3 : 0] data4, data5, data6, data7;    //  for S-BOX output of data
wire [15 : 0] data8, data9, data10, data11;  //  for left circular shift of data


wire [31 : 0] key0, key1, key2, key3;			// for S-BOX of key
wire [31 : 0] key4, key5, key6, key7;			// for feistel transformation of key

wire [31 : 0] key_RC;	// for RC xored output

// Store S-BOX array
reg [3:0] ROM [0:15];
initial
	begin
		ROM[0] <= 4'h6;
		ROM[1] <= 4'h5;
		ROM[2] <= 4'hC;
		ROM[3] <= 4'hA;
		ROM[4] <= 4'h1;
		ROM[5] <= 4'hE;
		ROM[6] <= 4'h7;
		ROM[7] <= 4'h9;
		ROM[8] <= 4'hB;
		ROM[9] <= 4'h0;
		ROM[10] <= 4'h3;
		ROM[11] <= 4'hD;
		ROM[12] <= 4'h8;
		ROM[13] <= 4'hF;
		ROM[14] <= 4'h4;
		ROM[15] <= 4'h2;
	end
	
// stored array of RC
reg [4:0] RC [0:24];
initial
	begin
		RC[0] <= 5'b00001;	// 0x01
		RC[1] <= 5'b00010;	//	0x02
		RC[2] <= 5'b00100;	//	0x04
		RC[3] <= 5'b01001;	// 0x09
		RC[4] <= 5'b10010;	//	0x12
		RC[5]	<=	5'b00101;	//	0x05
		RC[6]	<=	5'b01011;	//	0x0B
		RC[7]	<=	5'b10110;	//	0x16
		RC[8]	<=	5'b01100;	// 0x0C
		RC[9]	<=	5'b11001;	//	0x19
		RC[10] <= 5'b10011;	//	0x13
		RC[11] <= 5'b00111;	//	0x07
		RC[12] <= 5'b01111;	//	0x0F
		RC[13] <= 5'b11111;	// 0x1F
		RC[14] <= 5'b11110;	//	0x1E
		RC[15] <= 5'b11100;	//	0x1C
		RC[16] <= 5'b11000;	//	0x18
		RC[17] <= 5'b10001;	//	0x11
		RC[18] <= 5'b00011;	//	0x03
		RC[19] <= 5'b00110;	//	0x06
		RC[20] <= 5'b01101;	//	0x0D
		RC[21] <= 5'b11011;	// 0x1B
		RC[22] <= 5'b10111;	//	0x17
		RC[23] <= 5'b01110;	//	0x0E
		RC[24] <= 5'b11101;	//	0x1D
	end

//  Data Layer  starts --->>
// Data XOR
assign data0 = data_row_0[3:0] ^ key_row_0[3:0];
assign data1 = data_row_1[3:0] ^ key_row_1[3:0];
assign data2 = data_row_2[3:0] ^ key_row_2[3:0];
assign data3 = data_row_3[3:0] ^ key_row_3[3:0];

// Data S-Box
assign {data7[0],data6[0],data5[0],data4[0]} = ROM[{data3[0], data2[0],data1[0],data0[0]}];
assign {data7[1],data6[1],data5[1],data4[1]} = ROM[{data3[1], data2[1],data1[1],data0[1]}];
assign {data7[2],data6[2],data5[2],data4[2]} = ROM[{data3[2], data2[2],data1[2],data0[2]}];
assign {data7[3],data6[3],data5[3],data4[3]} = ROM[{data3[3], data2[3],data1[3],data0[3]}];


// Post-Whitening Key XOR
assign data8 = data_row_0 ^ key_row_0[15:0];
assign data9 = data_row_1 ^ key_row_1[15:0];
assign data10 = data_row_2 ^ key_row_2[15:0];    							
assign data11 = data_row_3 ^ key_row_3[15:0];

											
// Key Schedulling starts  --->>
// Key S-box
assign {key3[0],key2[0],key1[0],key0[0]} = ROM [{key_row_3[0],key_row_2[0],key_row_1[0],key_row_0[0]}];
assign {key3[1],key2[1],key1[1],key0[1]} = ROM [{key_row_3[1],key_row_2[1],key_row_1[1],key_row_0[1]}];
assign {key3[2],key2[2],key1[2],key0[2]} = ROM [{key_row_3[2],key_row_2[2],key_row_1[2],key_row_0[2]}];
assign {key3[3],key2[3],key1[3],key0[3]} = ROM [{key_row_3[3],key_row_2[3],key_row_1[3],key_row_0[3]}];
assign {key3[4],key2[4],key1[4],key0[4]} = ROM [{key_row_3[4],key_row_2[4],key_row_1[4],key_row_0[4]}];
assign {key3[5],key2[5],key1[5],key0[5]} = ROM [{key_row_3[5],key_row_2[5],key_row_1[5],key_row_0[5]}];
assign {key3[6],key2[6],key1[6],key0[6]} = ROM [{key_row_3[6],key_row_2[6],key_row_1[6],key_row_0[6]}];
assign {key3[7],key2[7],key1[7],key0[7]} = ROM [{key_row_3[7],key_row_2[7],key_row_1[7],key_row_0[7]}];

assign key0[31:8] = key_row_0[31:8];	// Other bits of key as it is
assign key1[31:8] = key_row_1[31:8];	// Other bits of key as it is
assign key2[31:8] = key_row_2[31:8];	// Other bits of key as it is
assign key3[31:8] = key_row_3[31:8];	// Other bits of key as it is

// Feistel Transformation of key
assign key4 = {key0[23:0],key0[31:24]} ^ key1; 	//	<<<8
assign key5 = key2;
assign key6 = {key2[15:0],key2[31:16]} ^ key3;	//	<<<16
assign key7 = key0;

// RC XOR
assign key_RC[4:0] = key4[4:0] ^ RC[i];
assign key_RC[31:5] = key4[31:5];

// FSM Starts	---->
always @(posedge clk)
		begin
			if(rst == 1'b1)
				begin
					data_row_0 <= 0;
					data_row_1 <= 0;
					data_row_2 <= 0;
					data_row_3 <= 0;
					key_row_0 <= 0;
					key_row_1 <= 0;
					key_row_2 <= 0;
					key_row_3 <= 0;
					i <= 5'b00000;
					i2 <= 2'b00;
					state <= 3'b000;
				end
			else
				begin
					case(state)
						3'b000 : 	begin
											data_row_0 <= data_in_0;
											data_row_1 <= data_in_1;
											data_row_2 <= data_in_2;
											data_row_3 <= data_in_3;
											key_row_0 <= key_in_0;
											key_row_1 <= key_in_1;
											key_row_2 <= key_in_2;
											key_row_3 <= key_in_3;
											state <= 3'b001;
										end
						3'b001 : 	begin
											i2 <= i2 + 2'b01;
											if (i2 < 2'b11)
												begin
													
													data_row_0 <= {data4,data_row_0[15:4]};
													data_row_1 <= {data5,data_row_1[15:4]};
													data_row_2 <= {data6,data_row_2[15:4]};
													data_row_3 <= {data7,data_row_3[15:4]};
													
													key_row_0 <= {key_row_0[3:0],key_row_0[31:4]};
													key_row_1 <= {key_row_1[3:0],key_row_1[31:4]};
													key_row_2 <= {key_row_2[3:0],key_row_2[31:4]};
													key_row_3 <= {key_row_3[3:0],key_row_3[31:4]};
													state <= 3'b001;
												end
											else
												begin
													
													data_row_0 <= {data4,data_row_0[15:4]};
													data_row_1 <= {data5[2:0],data_row_1[15:4],data5[3]};
													data_row_2 <= {data_row_2[7:4],data6,data_row_2[15:8]};
													data_row_3 <= {data_row_3[6:4],data7,data_row_3[15:7]};
													
													key_row_0 <= {key_row_0[19:0],key_row_0[31:20]};
													key_row_1 <= {key_row_1[19:0],key_row_1[31:20]};
													key_row_2 <= {key_row_2[19:0],key_row_2[31:20]};
													key_row_3 <= {key_row_3[19:0],key_row_3[31:20]};
													state <= 3'b010;
												end
										end
						3'b010 : 	begin
											key_row_0 <= key_RC;
											key_row_1 <= key5;
											key_row_2 <= key6;
											key_row_3 <= key7;
											i <= i + 5'b00001;
											i2 <= 2'b00;
											if (i < 5'b11000)
												state <= 3'b001;
											else
												state <= 3'b011;
										end
						3'b011 : 	begin
											data_row_0 <= data8;
											data_row_1 <= data9;
											data_row_2 <= data10;
											data_row_3 <= data11;
											state <= 3'b100;
										end
						3'b100 : 	;
						default : 	;
					endcase
				end
		end

///////////////////////////////////////////////    assign Output      //////////////////////////////////////

assign data_out = {data_row_3,data_row_2,data_row_1,data_row_0};

///////////////////////////////////////////////////////////////////////////////////////////////////////////
endmodule
