"""OpenFOAM v1912 case dictionaries in X downstream, Y up, Z left (metres)."""

import math
import struct
from pathlib import Path

import numpy as np

KITS = {"frontWing", "splitter", "sidepods", "floor", "diffuser", "rearWing"}
LEVELS = {"coarse": (52, 3), "standard": (64, 3), "fine": (72, 4)}
STL = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("patch", "<u2")])


def number(v, low, high, name):
    if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f"{name} 超出本地求解范围 [{low}, {high}]")
    return v


def validate(m, raw):
    s = m["setup"]
    b, v = s["boundary"], s["vehicle"]
    model = v.get("model", "al01")
    if model not in ("al01", "bmw-m4-gt3"):
        raise ValueError("未知车型")
    number(b["windKmh"], 0, 400, "风速 km/h")
    if not b["windKmh"]:
        raise ValueError("零风速时 Cp 无定义")
    number(b["yawDeg"], -15, 15, "侧偏角")
    number(b["temperatureC"], -65, 65, "气温")
    number(b["altitudeM"], -500, 11000, "海拔")
    number(v["wheelbaseM"], 1, 6, "轴距")
    number(v["wheelRadiusM"], 0.15, 0.65, "轮胎半径")
    number(v["frontalAreaM2"], 0.2, 6, "迎风面积")
    if b["densityOverrideKgM3"] is not None:
        number(b["densityOverrideKgM3"], 0.15, 2, "空气密度")
    if (
        b["windKmh"] / 3.6 / math.sqrt(1.4 * 287.05287 * (b["temperatureC"] + 273.15))
        > 0.3
    ):
        raise ValueError("马赫数超过 0.30，本地不可压缩求解器不适用")
    if type(m["maxIterations"]) != int or m["quality"] not in LEVELS:
        raise ValueError("无效求解设置")
    number(m["maxIterations"], 20, 1500, "迭代上限")
    if set(s["installed"]) != KITS or any(
        type(x) != bool
        for x in [
            *s["installed"].values(),
            b["movingGround"],
            b["rotatingWheels"],
            s["drsOpen"],
        ]
    ):
        raise ValueError("装配或边界开关无效")
    if model == "bmw-m4-gt3" and (s["installed"]["frontWing"] or s["installed"]["sidepods"] or s["drsOpen"]):
        raise ValueError("BMW M4 GT3 的装配与车型不符")
    names = [p["name"] for p in m["patches"]]
    expected = {
        "bodyWheels",
        *(f"wheel{i}" for i in range(4)),
        *(k for k in KITS if s["installed"][k]),
    }
    if len(names) != len(expected) or set(names) != expected:
        raise ValueError("表面分区与装配不匹配")
    n = struct.unpack_from("<I", raw, 80)[0] if len(raw) >= 84 else 0
    if not 0 < n <= 450000 or len(raw) != 84 + 50 * n:
        raise ValueError("二进制 STL 长度无效")
    tri = np.frombuffer(raw, STL, offset=84)
    if (
        not np.isfinite(tri["v"]).all()
        or np.max(np.abs(tri["v"])) > 12
        or set(np.unique(tri["patch"])) != set(range(len(names)))
    ):
        raise ValueError("三角面坐标或分区无效")
    for i, p in enumerate(m["patches"]):
        if p["name"].startswith("wheel"):
            number(p.get("wheelRadiusM", v["wheelRadiusM"]), 0.15, 0.65, "车轮半径")
            center = p["wheelCenter"]
            if len(center) != 3 or any(
                type(x) not in (float, int) or not math.isfinite(x) for x in center
            ):
                raise ValueError("轮心无效")
            verts = tri["v"][tri["patch"] == i].reshape(-1, 3)
            if np.max(np.abs((verts.min(0) + verts.max(0)) / 2 - center)) > 0.08:
                raise ValueError("轮心与表面不匹配")
    return n


def header(name, kind="dictionary"):
    return f"FoamFile {{ version 2.0; format ascii; class {kind}; object {name}; }}\n"


def vector(v):
    return "(" + " ".join(f"{x:.10g}" for x in v) + ")"


def write_case(root, m):
    s = m["setup"]
    v, b = s["vehicle"], s["boundary"]
    speed = b["windKmh"] / 3.6
    yaw = math.radians(b["yawDeg"])
    temp = b["temperatureC"] + 273.15
    rho = b["densityOverrideKgM3"] or 101325 * (
        1 - 0.0065 * b["altitudeM"] / 288.15
    ) ** (9.80665 / (287.05287 * 0.0065)) / (287.05287 * temp)
    nu = 1.716e-5 * (temp / 273.15) ** 1.5 * (273.15 + 110.4) / (temp + 110.4) / rho
    u = vector([speed * math.cos(yaw), 0, speed * math.sin(yaw)])
    belt = speed * math.cos(yaw) if b["movingGround"] else 0
    patches = m["patches"]
    for d in ["system", "0", "constant/triSurface"]:
        (root / d).mkdir(parents=True, exist_ok=True)

    def write(path, text, kind="dictionary"):
        (root / path).write_text(header(Path(path).name, kind) + text)

    tri = np.fromfile(root / "surface.stl", STL, offset=84)
    for i, p in enumerate(patches):
        part = tri[tri["patch"] == i].copy()
        norms = np.cross(
            part["v"][:, 1] - part["v"][:, 0], part["v"][:, 2] - part["v"][:, 0]
        )
        length = np.linalg.norm(norms, axis=1)
        valid = length > 1e-10
        part = part[valid]
        part["n"] = norms[valid] / length[valid, None]
        part["patch"] = 0
        if not len(part):
            raise ValueError("分区没有有效三角面")
        (root / "constant/triSurface" / (p["name"] + ".stl")).write_bytes(
            bytes(80) + struct.pack("<I", len(part)) + part.tobytes()
        )
    n, lev = LEVELS[m["quality"]]
    L = v["wheelbaseM"]
    x0, x1, zmax, ymax = -2 * L, 4 * L + 2, 4.8, 4.8
    dx = (x1 - x0) / n
    coords = [
        (x0, 0, -zmax),
        (x1, 0, -zmax),
        (x1, ymax, -zmax),
        (x0, ymax, -zmax),
        (x0, 0, zmax),
        (x1, 0, zmax),
        (x1, ymax, zmax),
        (x0, ymax, zmax),
    ]
    write(
        "system/blockMeshDict",
        f"""
scale 1; vertices ({" ".join(map(vector, coords))});
blocks (hex (0 1 2 3 4 5 6 7) ({n} {round(ymax / dx)} {round(2 * zmax / dx)}) simpleGrading (1 1 1));
edges (); boundary (
inlet {{type patch; faces ((0 4 7 3));}} outlet {{type patch; faces ((1 2 6 5));}}
road {{type wall; faces ((0 1 5 4));}} roof {{type patch; faces ((3 7 6 2));}}
sideMinus {{type patch; faces ((0 3 2 1));}} sidePlus {{type patch; faces ((4 5 6 7));}}
); mergePatchPairs ();
""",
    )
    geom = "\n".join(
        f"{p['name']}.stl {{type triSurfaceMesh; name {p['name']};}}" for p in patches
    )
    refinements = "\n".join(
        f"{p['name']} {{level ({lev} {lev}); patchInfo {{type wall;}}}}"
        for p in patches
    )
    write(
        "system/snappyHexMeshDict",
        f"""
castellatedMesh true; snap true; addLayers false;
geometry {{ {geom}
nearCar {{type searchableBox; min (-1.5 0 -1.45); max ({L + 1.7:g} 1.6 1.45);}} }}
castellatedMeshControls {{
 maxLocalCells 1500000; maxGlobalCells 1500000; minRefinementCells 0; nCellsBetweenLevels 2;
 features (); refinementSurfaces {{{refinements}}} resolveFeatureAngle 35;
 refinementRegions {{ nearCar {{ mode inside; levels ((1e15 1)); }} }}
 locationInMesh ({x0 + 0.37:g} 2.31 2.17); allowFreeStandingZoneFaces true;
}}
snapControls {{ nSmoothPatch 4; tolerance 1.6; nSolveIter 30; nRelaxIter 6; nFeatureSnapIter 0; }}
addLayersControls {{ relativeSizes true; layers {{}} expansionRatio 1.2; finalLayerThickness 0.3; minThickness 0.1;
 nGrow 0; featureAngle 60; nRelaxIter 3; nSmoothSurfaceNormals 1; nSmoothNormals 3; nSmoothThickness 10;
 maxFaceThicknessRatio 0.5; maxThicknessToMedialRatio 0.3; minMedialAxisAngle 90; nBufferCellsNoExtrude 0; nLayerIter 50; }}
meshQualityControls {{
 #includeEtc "caseDicts/mesh/generation/meshQualityDict.cfg"
 // Apply the final skewness criterion while snapping the boundary as well.
 maxBoundarySkewness 4;
}}
mergeTolerance 1e-6;
""",
    )
    names = " ".join(p["name"] for p in patches)
    write(
        "system/controlDict",
        f"""
application simpleFoam; startFrom startTime; startTime 0; stopAt endTime; endTime {m["maxIterations"]};
deltaT 1; writeControl timeStep; writeInterval {m["maxIterations"]}; purgeWrite 1; writeFormat ascii;
writePrecision 8; writeCompression off; timeFormat general; timePrecision 8; runTimeModifiable false;
functions {{ aero {{ type forceCoeffs; libs ("libforces.so"); patches ({names}); rho rhoInf; rhoInf {rho:.10g};
 CofR (0 0 0); liftDir (0 -1 0); dragDir {vector([math.cos(yaw), 0, math.sin(yaw)])}; pitchAxis (0 0 1);
 magUInf {speed:.10g}; lRef {L:g}; Aref {v["frontalAreaM2"]:g}; log true; writeControl timeStep; writeInterval 1; }} }}
""",
    )
    write(
        "system/fvSchemes",
        """
ddtSchemes {default steadyState;}
gradSchemes {default cellLimited Gauss linear 1;}
divSchemes {default none; div(phi,U) bounded Gauss upwind; div(phi,k) bounded Gauss upwind;
 div(phi,omega) bounded Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear;}
laplacianSchemes {default Gauss linear limited 0.5;}
interpolationSchemes {default linear;} snGradSchemes {default limited 0.5;}
wallDist {method meshWave;}
""",
    )
    write(
        "system/fvSolution",
        """
potentialFlow {nNonOrthogonalCorrectors 6;}
solvers { Phi {solver PCG; preconditioner DIC; tolerance 1e-7; relTol 0.01;}
 p {solver GAMG; tolerance 1e-7; relTol 0.1; smoother GaussSeidel;}
 "(U|k|omega)" {solver smoothSolver; smoother symGaussSeidel; tolerance 1e-7; relTol 0.1;}}
SIMPLE { nNonOrthogonalCorrectors 1; consistent no; residualControl {p 1e-4; U 1e-4; k 1e-4; omega 1e-4;} }
relaxationFactors {fields {p 0.14;} equations {U 0.35; k 0.45; omega 0.45;}}
""",
    )
    write(
        "constant/transportProperties",
        f"transportModel Newtonian; nu [0 2 -1 0 0 0 0] {nu:.12g};",
    )
    write(
        "constant/turbulenceProperties",
        "simulationType RAS; RAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }",
    )
    k = 1.5 * (speed * 0.02) ** 2
    spec = {
        "U": ("[0 1 -1 0 0 0 0]", u),
        "p": ("[0 2 -2 0 0 0 0]", "0"),
        "k": ("[0 2 -2 0 0 0 0]", f"{k:.10g}"),
        "omega": ("[0 0 -1 0 0 0 0]", f"{math.sqrt(k) / (0.09**0.25 * 0.12):.10g}"),
        "nut": ("[0 2 -1 0 0 0 0]", "0"),
    }
    for name, (dim, value) in spec.items():
        fixed = "type fixedValue; value uniform " + value + ";"
        zero = "type zeroGradient;"
        inlet = zero if name == "p" else fixed
        outlet = (
            fixed
            if name == "p"
            else "type inletOutlet; inletValue uniform "
            + value
            + "; value uniform "
            + value
            + ";"
        )
        if name == "nut":
            inlet = outlet = "type calculated; value uniform 0;"
        # At yaw the windward side admits the imposed freestream and the leeward side discharges.
        # At zero yaw, both distant side walls use slip/zero normal flux.
        side_wall = "type slip;" if name == "U" else (inlet if name == "nut" else zero)
        side_minus, side_plus = (
            (side_wall, side_wall)
            if yaw == 0
            else ((inlet, outlet) if yaw > 0 else (outlet, inlet))
        )
        walls = {
            "U": "type fixedValue; value uniform (0 0 0);",
            "p": zero,
            "k": "type kqRWallFunction; value uniform " + value + ";",
            "omega": "type omegaWallFunction; value uniform " + value + ";",
            "nut": "type nutkWallFunction; value uniform 0;",
        }
        wall = walls[name]
        road = (
            wall
            if name != "U"
            else f"type fixedValue; value uniform ({belt:.10g} 0 0);"
        )
        bc = {
            "inlet": inlet,
            "outlet": outlet,
            "road": road,
            "roof": "type slip;" if name == "U" else zero,
            "sideMinus": side_minus,
            "sidePlus": side_plus,
        }
        for p in patches:
            patch_wall = wall
            if name == "U" and "wheelCenter" in p and b["rotatingWheels"]:
                omega = speed * math.cos(yaw) / p.get("wheelRadiusM", v["wheelRadiusM"])
                patch_wall = f"type rotatingWallVelocity; origin {vector(p['wheelCenter'])}; axis (0 0 1); omega {omega:.10g}; value uniform (0 0 0);"
            bc[p["name"]] = patch_wall
        boundaries = "\n".join(f"{p} {{ {expr} }}" for p, expr in bc.items())
        write(
            "0/" + name,
            f"dimensions {dim}; internalField uniform {value};\nboundaryField {{\n{boundaries}\n}}",
            "volVectorField" if name == "U" else "volScalarField",
        )
