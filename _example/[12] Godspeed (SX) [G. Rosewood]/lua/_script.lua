local checked = false
local mod_plr = {}

-- FRAME_RATE = 60

-- EASING --
local path = GAMESTATE:GetCurrentSong():GetSongDir()..'lua/'
loadfile(path..'easing.lua')()
loadfile(path..'modhelpers.lua')()
loadfile(path.."mods.lua")()

local function Plr(pn)
	if GAMESTATE:IsPlayerEnabled(pn-1) then
		return SCREENMAN:GetTopScreen():GetChild('PlayerP'..pn)
	else
		return nil
	end
end
function GetJud(pn)
	return _G['jud'..pn]
end
function GetCom(pn)
	return _G['com'..pn]
end


function mod_do(str,pn)
	if pn then
		if GAMESTATE:IsPlayerEnabled(pn-1) then
			taronuke_mods(str,pn)
		end
	else
		for pn=1,2 do
			if GAMESTATE:IsPlayerEnabled(pn-1) then
				taronuke_mods(str,pn)
			end
		end
	end
end

-- ALIASES --
--These make it so the syntax for the table entries matches the syntax for the nITG template.
--If you want to prefix all your calls with "modhelpers.", "ease.", etc., then you won't need this and can remove this section.
local linear, inQuad, outQuad, inOutQuad, outInQuad, inCubic, outCubic, inOutCubic, outInCubic, inQuart,outQuart, inOutQuart, outInQuart, inQuint, outQuint, inOutQuint, outInQuint, inSine, outSine, inOutSine,outInSine, inExpo, outExpo, inOutExpo, outInExpo, inCirc, outCirc, inOutCirc, outInCirc, inElastic,outElastic, inOutElastic, outInElastic, inBack, outBack, inOutBack, outInBack, inBounce, outBounce,inOutBounce, outInBounce = ease.linear, ease.inQuad, ease.outQuad, ease.inOutQuad, ease.outInQuad,ease.inCubic, ease.outCubic, ease.inOutCubic, ease.outInCubic, ease.inQuart, ease.outQuart,ease.inOutQuart, ease.outInQuart, ease.inQuint, ease.outQuint, ease.inOutQuint, ease.outInQuint,ease.inSine, ease.outSine, ease.inOutSine, ease.outInSine, ease.inExpo, ease.outExpo, ease.inOutExpo,ease.outInExpo, ease.inCirc, ease.outCirc, ease.inOutCirc, ease.outInCirc, ease.inElastic,ease.outElastic, ease.inOutElastic, ease.outInElastic, ease.inBack, ease.outBack, ease.inOutBack,ease.outInBack, ease.inBounce, ease.outBounce, ease.inOutBounce, ease.outInBounce

local perframe, mod_insert, mod2_insert, mod_ease, mod_perframe, mod_message, mod_blacklist, simple_m0d, simple_m0d2, simple_m0d3, mod_wiggle, mod_spring, mod_springt, mod_springt2, mod_spring_adjustable, mod_onebeat, switcfino_add, switcfino_reset, mod_sugarkiller, modulo, reverseRotation, randomXD, mod_bounce, ease_wiggle, ease_wiggleAbs = modhelpers.perframe, modhelpers.mod_insert, modhelpers.mod2_insert, modhelpers.mod_ease, modhelpers.mod_perframe, modhelpers.mod_message, modhelpers.mod_blacklist, modhelpers.simple_m0d, modhelpers.simple_m0d2, modhelpers.simple_m0d3, modhelpers.mod_wiggle, modhelpers.mod_spring, modhelpers.mod_springt, modhelpers.mod_springt2, modhelpers.mod_spring_adjustable, modhelpers.mod_onebeat, modhelpers.switcfino_add, modhelpers.switcfino_reset, modhelpers.mod_sugarkiller, modhelpers.modulo,modhelpers.reverseRotation, modhelpers.randomXD, modhelpers.mod_bounce, modhelpers.ease_wiggle, modhelpers.ease_wiggleAbs

local m = mod_insert
local m2 = mod_message
local me = mod_ease
local mb = mod_bounce

local l = 'len'
local e = 'end'

mod_firstSeenBeat = GAMESTATE:GetSongBeat() --necessary to prevent long freezes

local poptions = {GAMESTATE:GetPlayerState(0):GetPlayerOptions('ModsLevel_Song'), GAMESTATE:GetPlayerState(1):GetPlayerOptions('ModsLevel_Song')}

---------------------------------------------------------------------------------------
----------------------Begin tables 'n stuff--------------------------------------------
---------------------------------------------------------------------------------------

--beat based mods
--{beat_start, beat_end, mods, len_or_end, player_number}
mods = {
	{0,9999,'*1000 no beat, *1000 no drunk, *1000 no tipsy, *1000 no invert, *1000 no flip, *1000 no dizzy','end'},
}

--this is both a message broadcaster and a function runner
--if you put {beat,'String'}, then 'String' is broadcast as a message on that beat
--if you put {beat,function() somecode end}, then function() is run at that beat
--see example on beat 32

local curaction = 1
--{beat,thing,persists}
mod_actions = {

}
-- moved all #ATTACKS to lua tables, prevents deactivation of existing lua mods
local mod_time = {
	{0.00, 999,'*1 0 Dark1, *1 0 Dark2, *1 0 Dark3, *1 0 Dark4, *1 0 PulseOuter, *1 0 PulseOffset, *1 0 Wave, *1 0 Bumpy3, *1 0 BumpyPeriod, *1 0 Stealth, *1 0 Blind, *1 0 Sudden, *1 0 Tipsy, *1 0 Drunk, *1 0 Dark', 'len'}, -- emulate #ATTACK clearall by resetting each mod used to 0 with an activation rate of 1 
}
			
--beat-based ease mods
--{time_start, time_end, mod_start, mod_end, mod, len_or_end, ease_type, player_number, sustaintime, optional_param1, optional_param2}
--valid ease types are:
	--linear
	--inQuad    outQuad    inOutQuad    outInQuad
	--inCubic   outCubic   inOutCubic   outInCubic
	--inQuart   outQuart   inOutQuart   outInQuart
	--inQuint   outQuint   inOutQuint   outInQuint
	--inSine    outSine    inOutSine    outInSine
	--inExpo    outExpo    inOutExpo    outInExpo
	--inCirc    outCirc    inOutCirc    outInCirc
	--inElastic outElastic inOutElastic outInElastic    --can take 2 optional parameters - amplitude & period
	--inBack    outBack    inOutBack    outInBack       --can take 1 optional parameter  - spring amount
	--inBounce  outBounce  inOutBounce  outInBounce
	
mods_ease = {
	-- EXAMPLE TWEEN: from beat 0 to 4, make rotationz go from 360 to 0 with the inOutBack tween
	--{0,4,360,0,'rotationz','end',inOutBack},
}

mod_perframes = {
	
}

local function mpf(s,e,f)
	table.insert(mod_perframes,{s,e,f})
end
				--	beat	len		(start/end)	mod			len (ease func)
				me(77,0.75,250,0,'Bumpy1',l,outQuad)
				me(77,0.75,-125,0,'BumpyPeriod',l,outQuad)		
				me(77,0.75,75,0,'Wave',l,outElastic)	

				me(78.5,0.75,250,0,'Bumpy2',l,outQuad)
				me(78.5,0.75,-125,0,'BumpyPeriod',l,outQuad)	
				me(78.5,0.75,75,0,'Wave',l,outElastic)	

				me(118, 1.5,50,	1, 'hidden','len', outInQuad)
				me(134, 1.5,50,	1, 'hidden','len', outInQuad)

				me(141,0.75,250,0,'Bumpy1',l,outQuad)
				me(141,0.75,250,0,'Bumpy2',l,outQuad)
				me(141,0.75,-125,0,'BumpyPeriod',l,outQuad)	
				me(141,0.75,75,0,'Wave',l,outElastic)	
				me(142.5,0.75,250,0,'Bumpy2',l,outQuad)
				me(142.5,0.75,-125,0,'BumpyPeriod',l,outQuad)	

				me(150, 1.5,50,	1, 'hidden','len', outInQuad)
				me(166, 1.5,50,	1, 'hidden','len', outInQuad)
				
				me(206.5,0.75,350,0,'Bumpy2',l,outQuad)
				me(206.5,0.75,-125,0,'BumpyPeriod',l,outQuad)	
				me(206.5,0.75,75,0,'Wave',l,outElastic)	
				me(207.5,0.75,350,0,'Bumpy3',l,outQuad)
				me(207.5,0.75,-125,0,'BumpyPeriod',l,outQuad)	

				me(246, 1.5,50,	1, 'hidden','len', outInQuad)
				
				me(253,0.75,250,0,'Bumpy4',l,outQuad)
				me(253,0.75,-125,0,'BumpyPeriod',l,outQuad)	
				me(253,0.75,75,0,'Wave',l,outElastic)	

				me(262, 1.5,50,	1, 'hidden','len', outInQuad)

				me(302.5,0.75,350,0,'Bumpy3',l,outQuad)
				me(302.5,0.75,-125,0,'BumpyPeriod',l,outQuad)	
				me(302.5,0.75,75,0,'Wave',l,outElastic)
				
				me(304, 0.5,25,	0, 'beat','len', outBounce)
				me(304, 4,50,	1, 'hidden','len', outInQuad)
				me(308, 0.5,25,	0, 'beat','len', outBounce)
				me(308, 4,50,	1, 'hidden','len', outInQuad)

				me(312, 0.5,25,	0, 'beat','len', outBounce)
				me(312, 4,50,	1, 'hidden','len', outInQuad)

				me(316, 0.5,25,	0, 'beat','len', outBounce)
				me(316, 4,75,	1, 'hidden','len', outInQuad)
				
local function modtable_compare(a,b)
	return a[1] < b[1]
end

if table.getn(mod_actions) > 1 then
	table.sort(mod_actions, modtable_compare)
end

local globaloffset = PREFSMAN:GetPreference'GlobalOffsetSeconds'

local ac = Def.ActorFrame{
	Name= "xtl_actor_d",
	Def.Actor{ OnCommand= function(s) mod_firstSeenBeat = GAMESTATE:GetSongBeat() s:sleep(9e9) end },
	Def.Actor{ InitCommand= function(s) my_auxvar = s end,
	},
	Def.ActorFrame{
		
		OnCommand=function(s)
			-- s:queuecommand('Update')
			-- use SetUpdateFunction as opposed to an UpdateCommand loop, makes easing look smoother in general and makes activation precision similar to how it is with #ATTACKS
			s:SetUpdateFunction(function()
				local beat = GAMESTATE:GetSongBeat()
				-- account for global offset with time based mods
				local second = GAMESTATE:GetCurMusicSeconds() + globaloffset
				
				if beat and not checked then
				
					--name players, judgment and combo
					for pn=1,2 do
						_G['P'..pn] = SCREENMAN:GetTopScreen():GetChild('PlayerP'..pn) or nil
						if _G['P'..pn] then
							_G['jud'..pn] = _G['P'..pn]:GetChild('Judgment')
							_G['com'..pn] = _G['P'..pn]:GetChild('Combo')
						end
						
					end
					
					screen = SCREENMAN:GetTopScreen()
					checked = true --let this only run once
					
				end
				
				
				
				---------------------------------------------------------------------------------------
				----------------------Begin table handlers---------------------------------------------
				---------------------------------------------------------------------------------------
				
				disable = false
				if disable ~= true and beat > mod_firstSeenBeat+0.1 and checked then
					
					-----------------------
					-- Player mod resets --
					-----------------------
					-- for i=1,2 do
						--mod_do('clearall',i)
					-- end

					-- time based reader because we need to convert attacks to lua
					for i,v in ipairs(mod_time) do
						if v and table.getn(v) > 3 and v[1] and v[2] and v[3] and v[4] then
							if second >=v[1] then
								if (v[4] == 'len' and second <=v[1]+v[2]) or (v[4] == 'end' and second <=v[2]) then
									if table.getn(v) == 5 then
										mod_do(v[3],v[5])
									else
										mod_do(v[3])
									end
								end
							end
						else
							v[1] = 0
							v[2] = 0
							v[3] = ''
							v[4] = 'error'
							SCREENMAN:SystemMessage('Bad mod in time-based table (line '..i..')')
						end
					end
					
					------------------------------------------------------------------------------
					-- custom mod reader by TaroNuke edited by WinDEU and re-stolen by TaroNuke --
					------------------------------------------------------------------------------
					for i,v in pairs(mods) do
						if v and table.getn(v) > 3 and v[1] and v[2] and v[3] and v[4] then
							if beat >=v[1] then
								if (v[4] == 'len' and beat <=v[1]+v[2]) or (v[4] == 'end' and beat <=v[2]) then
									if table.getn(v) == 5 then
										mod_do(v[3],v[5])
									else
										mod_do(v[3])
									end
								end
							end
						else
							v[1] = 0
							v[2] = 0
							v[3] = ''
							v[4] = 'error'
							SCREENMAN:SystemMessage('Bad mod in beat-based table (line '..i..')')
						end
					end
					
					--------------------------------------------------------------------------------------
					-- i dont know who this reader is but he looks like he is made out of EASE HAHAHAHA --
					-- original code by exschwasion, bastardized by taro for cmod support and less 'if' --
					--------------------------------------------------------------------------------------
					for i,v in pairs(mods_ease) do
						if v and table.getn(v) > 6 and v[1] and v[2] and v[3] and v[4] and v[5] and v[6] and v[7] then
							if beat >=v[1] then
								if (v[6] == 'len' and beat <=v[1]+v[2]) or (v[6] == 'end' and beat <=v[2]) then
									
									local duration = v[2]
									if v[6] == 'end' then duration = v[2] - v[1] end
									local curtime = beat - v[1]
									local diff = v[4] - v[3]
									local startstrength = v[3]
									local curve = v[7]
									local mod = v[5]
									
									local strength = curve(curtime, startstrength, diff, duration, v[10], v[11]) --extra parameters for back and elastic eases :eyes:
									
									if type(mod) == 'function' then
										mod(strength)
									else
										local modstr = v[5] == 'xmod' and strength..'x' or (v[5] == 'cmod' and 'C'..strength or strength..' '..v[5])
										mod_do('*10000 '..modstr,v[8]);
									end
									
								elseif (v[9] and ((v[6] == 'len' and beat <=v[1]+v[2]+v[9]) or (v[6] == 'end' and beat <=v[9]))) then
								
									local strength = v[4]
									if type(mod) == 'function' then
										mod(strength)
									else
										local modstr = v[5] == 'xmod' and strength..'x' or (v[5] == 'cmod' and 'C'..strength or strength..' '..v[5])
										mod_do('*10000 '..modstr,v[8]);
									end
									
								end
							end
						else
							SCREENMAN:SystemMessage('Bad mod in beat-based ease table (line '..i..')')
						end
					end
					
					--------------------
					-- Perframe stuff --
					--------------------
					
					----------------------------------------
					-- HBLBHCBLBJGBHL DO THIS EVERY FRAME --
					----------------------------------------
					
					if table.getn(mod_perframes)>0 then
						for i=1,table.getn(mod_perframes) do
							local a = mod_perframes[i]
							if beat > a[1] and beat < a[2] then
								a[3](beat)
							end
						end
					end
					
					---------------------------------------
					-- ACTION RPGS AINT GOT SHIT ON THIS --
					---------------------------------------
					while curaction<=table.getn(mod_actions) and GAMESTATE:GetSongBeat()>=mod_actions[curaction][1] do
						if mod_actions[curaction][3] or GAMESTATE:GetSongBeat() < mod_actions[curaction][1]+2 then
							if type(mod_actions[curaction][2]) == 'function' then
								mod_actions[curaction][2]()
							elseif type(mod_actions[curaction][2]) == 'string' then
								MESSAGEMAN:Broadcast(mod_actions[curaction][2])
							end
						end
						curaction = curaction+1
					end
					
				end
	---------------------------------------------------------------------------------------
	----------------------END DON'T TOUCH IT KIDDO-----------------------------------------
	---------------------------------------------------------------------------------------
				
			end)
		end,
	
	}
}

return ac