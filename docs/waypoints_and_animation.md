# Waypoints and Blender Animation System

## Overview

Waypoints are the core mechanism for defining camera animation paths in the Marionette system. They represent discrete points in time and space that define camera properties (location, rotation, lens/focal length, and look-at targets). The system then interpolates between these waypoints using Blender's built-in animation system.

## Waypoint Data Structure

A `Waypoint` (defined in [`marionette/src/marionette/camera_movements.py`](marionette/src/marionette/camera_movements.py)) is a Pydantic model containing:

- **`frame`**: The frame number when this waypoint is active
- **`location`**: Optional 3D position (x, y, z) in world space
- **`rotation`**: Optional rotation in degrees (x, y, z Euler angles)
- **`lens`**: Optional focal length (zoom level)
- **`look_at`**: Optional name of an object to track/point at

## How Waypoints Create Animation

### 1. Waypoint Processing Flow

When `GenericCameraMovement.apply()` is called, it:

1. **Sorts waypoints by frame** to ensure chronological order
2. **Iterates through each waypoint** and sets camera properties
3. **Inserts keyframes** into Blender's animation system for each property
4. **Manages constraints** for look-at functionality

### 2. Keyframe Insertion

For each waypoint, the system inserts keyframes into Blender's animation system:

- **Location keyframes**: Set via `camera.keyframe("location", frame=wp.frame)`
- **Rotation keyframes**: Set via `camera.keyframe("rotation_euler", frame=wp.frame)`
- **Lens keyframes**: Set via `camera.keyframe("lens", frame=wp.frame)` (stored on camera data block)

The `Animatable.keyframe()` method (in [`marionette/src/marionette/mixins.py`](marionette/src/marionette/mixins.py)):

1. Determines if the property is on the Object or Data block
2. Calls Blender's `keyframe_insert()` API
3. Finds the corresponding F-Curve and sets interpolation type

### 3. Blender's Animation System Integration

**F-Curves**: Blender stores animation data in F-Curves (Function Curves), which are mathematical curves that define how a property changes over time. Each animated property gets its own F-Curve:

- `location.x`, `location.y`, `location.z` → 3 F-Curves
- `rotation_euler.x`, `rotation_euler.y`, `rotation_euler.z` → 3 F-Curves  
- `lens` → 1 F-Curve (on camera data)

**Keyframe Points**: Each waypoint creates keyframe points on these F-Curves. Blender then interpolates between keyframes based on the interpolation type (LINEAR, BEZIER, etc.).

**Interpolation**: The system applies the specified interpolation type (from `Interpolation` enum) to each keyframe point, controlling how the camera moves between waypoints:

- `LINEAR`: Constant speed
- `BEZIER`: Smooth, curved motion (default for GenericCameraMovement)
- `CONSTANT`: No interpolation (instant jumps)
- `BACK`: Overshoot and settle
- `BOUNCE`: Bouncing effect

### 4. Look-At Constraint System

When a waypoint has a `look_at` target, the system uses Blender's **Track To constraint**:

1. **Creates/updates constraint**: A `TRACK_TO` constraint named "Marionette_LookAt" is added to the camera
2. **Animates constraint influence**: The constraint's `influence` property is keyframed:
   - Starts at 0.0 (disabled) at the previous waypoint frame
   - Ramps to 1.0 (fully active) at the current waypoint frame
3. **Smooth transitions**: When switching from look-at to manual rotation (or vice versa), the constraint influence is smoothly animated to prevent jarring camera movements

The constraint automatically calculates rotation to point the camera's negative Z-axis at the target object, while keeping the Y-axis up.

## Example Flow

```python
# Define waypoints
waypoints = [
    Waypoint(frame=1, location=(0, 0, 5)),           # Start position
    Waypoint(frame=50, location=(10, 0, 5)),         # Move right
    Waypoint(frame=100, location=(10, 0, 5), look_at="Monster"),  # Start tracking
    Waypoint(frame=150, location=(10, 5, 5), lens=85.0)  # Move up, zoom in, stop tracking
]

# Apply movement
movement = GenericCameraMovement(waypoints, interpolation=Interpolation.BEZIER)
movement.apply(camera)
```

This creates:

- Location keyframes at frames 1, 50, 100, 150
- Rotation keyframes at frames 1, 50, 100, 150 (with constraint active between 100-150)
- Lens keyframe at frame 150
- Constraint influence keyframes transitioning smoothly

## Architecture Diagram

```mermaid
flowchart TD
    A[Waypoint Definition] --> B[GenericCameraMovement.apply]
    B --> C{For each Waypoint}
    C --> D[Set Camera Properties]
    D --> E{Property Type}
    E -->|location| F[Insert Location Keyframes]
    E -->|rotation| G[Insert Rotation Keyframes]
    E -->|lens| H[Insert Lens Keyframes]
    E -->|look_at| I[Setup Track To Constraint]
    
    F --> J[Blender keyframe_insert API]
    G --> J
    H --> J
    I --> K[Animate Constraint Influence]
    K --> J
    
    J --> L[Blender Animation System]
    L --> M[F-Curves Created]
    M --> N[Keyframe Points Added]
    N --> O[Interpolation Applied]
    O --> P[Blender Interpolates Between Frames]
    
    P --> Q[Camera Animation During Render]
```

## Key Integration Points

1. **`bpy.types.Object.keyframe_insert()`**: Blender API call that creates keyframes
2. **`animation_data.action.fcurves`**: Blender's data structure storing animation curves
3. **`keyframe_points`**: Individual points on F-Curves that can have interpolation settings
4. **Constraints**: Blender's constraint system for automated behaviors (like tracking)
5. **Frame-based timing**: All animation is frame-based, matching Blender's timeline system

## Benefits of This Approach

- **Declarative**: Define what you want, not how to achieve it
- **Flexible**: Mix manual control (location/rotation) with automated (look_at)
- **Smooth**: Automatic interpolation between waypoints
- **Blender-native**: Uses Blender's standard animation system, visible in Graph Editor
- **Composable**: Can chain multiple movements together (see `test_camera_movement.py`)

## Technical Details

### Keyframe Insertion Process

The `Animatable.keyframe()` method handles the complexity of inserting keyframes into Blender:

1. **Property Detection**: Checks if the property exists on the Object or its Data block (e.g., `lens` is on `camera.data`, not `camera.obj`)
2. **Keyframe Creation**: Calls `target.keyframe_insert(data_path=data_path, frame=frame)` which creates the keyframe in Blender's animation system
3. **Interpolation Setting**: After insertion, finds the corresponding F-Curve and keyframe point, then sets the interpolation type

### Constraint Influence Animation

The look-at system uses constraint influence animation to smoothly transition between manual rotation and automatic tracking:

- When a waypoint enables `look_at`, the constraint influence animates from 0 to 1 between the previous waypoint and current waypoint
- When a waypoint disables `look_at` (by not specifying it), the constraint influence animates from 1 to 0 at that waypoint's frame
- This ensures smooth camera movement even when switching between tracking modes

### Frame-Based Timing

All animation is frame-based, which means:

- Waypoints specify exact frame numbers (e.g., frame 100)
- Blender interpolates between frames during playback/rendering
- The timeline in Blender shows all keyframes and allows manual editing
- Frame rate (FPS) affects playback speed but not the animation curve itself

## Usage Examples

### Simple Dolly Movement

```python
movement = GenericCameraMovement([
    Waypoint(frame=1, location=(0, 0, 5)),
    Waypoint(frame=100, location=(10, 0, 5))
], interpolation=Interpolation.LINEAR)
```

### Complex Cinematic Shot

```python
movement = GenericCameraMovement([
    Waypoint(frame=1, location=(0, -10, 3), rotation=(90, 0, 0)),
    Waypoint(frame=50, location=(5, -5, 3), lens=35.0),
    Waypoint(frame=100, location=(10, 0, 3), look_at="MainCharacter"),
    Waypoint(frame=150, location=(10, 0, 3), lens=85.0),  # Zoom in while tracking
    Waypoint(frame=200, location=(15, 5, 5), rotation=(75, 0, 0))  # Stop tracking, pan up
], interpolation=Interpolation.BEZIER)
```

### Chaining Movements

Multiple movements can be chained together:

```python
# First movement
dolly = DollyMovement(start_frame=1, end_frame=100, start_pos=(0, 0, 5), end_pos=(10, 0, 5))
scene.apply_movement(camera, dolly)

# Second movement using waypoints
waypoint_movement = GenericCameraMovement([
    Waypoint(frame=101, location=(10, 0, 5)),
    Waypoint(frame=200, location=(10, 0, 5), look_at="Target")
])
scene.apply_movement(camera, waypoint_movement)
```

## Debugging Tips

- **View in Blender**: Open the Graph Editor to see all F-Curves created by waypoints
- **Check Constraints**: In the Properties panel, view the camera's constraints to see the Track To constraint
- **Frame Stepping**: Use Blender's timeline to step through frames and verify camera positions
- **Interpolation Issues**: If motion looks wrong, check the interpolation type - BEZIER creates smooth curves, LINEAR creates straight lines

