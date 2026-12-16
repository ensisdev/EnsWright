# EnsWright 3D Block Display Ornegi — Tapinak / Kilic Kaidesi
# Test etmek icin: enswright preview3d examples/block_display_demo.mcfunction --out .enswright/demo-3d --render-png

summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:deepslate_bricks"},transformation:{translation:[-1.0f,0.0f,-1.0f],scale:[2.0f,0.4f,2.0f],left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f]}}
summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:gold_block"},transformation:{translation:[-0.6f,0.4f,-0.6f],scale:[1.2f,0.3f,1.2f],left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f]}}
summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:obsidian"},transformation:{translation:[-0.25f,0.7f,-0.25f],scale:[0.5f,0.9f,0.5f],left_rotation:[0f,0.38f,0f,0.92f],right_rotation:[0f,0f,0f,1f]}}
summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:diamond_block"},transformation:{translation:[-0.18f,1.65f,-0.18f],scale:[0.36f,0.95f,0.36f],left_rotation:[0f,0.38f,0f,0.92f],right_rotation:[0f,0f,0f,1f]}}
summon minecraft:block_display ~ ~ ~ {block_state:{Name:"minecraft:sea_lantern"},transformation:{translation:[-0.55f,2.05f,-0.12f],scale:[1.1f,0.22f,0.24f],left_rotation:[0f,0.38f,0f,0.92f],right_rotation:[0f,0f,0f,1f]}}
summon minecraft:text_display ~ ~ ~ {text:'{"text":"EnsWright Relic"}',billboard:"center",transformation:{translation:[0.0f,2.9f,0.0f],scale:[0.9f,0.3f,0.1f]}}
